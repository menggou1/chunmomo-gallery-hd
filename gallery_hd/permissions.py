"""Shared, deny-by-default resource policy. Labels never grant a licence."""
import re
from pathlib import Path
from jsonschema import Draft202012Validator

from .storage import GalleryError, read_json, write_json

ROOT = Path(__file__).resolve().parents[1]
LABELS = ("third_party_leakage", "authorized", "synthetic", "public")
RECORDS = ROOT / "catalog/permissions.json"
VALIDATOR = Draft202012Validator(read_json(ROOT / "catalog/permissions.schema.json"))
SCOPE_OPTIONS = {1: "original", 2: "preview", 3: "thumbnail", 4: "archive"}
REQUIRED_FIELDS = ("processingAllowed", "privateUploadAllowed", "redistributionVerified",
                   "maintainerApproved", "scope", "evidence", "reviewer")


def validate_records(value):
    if next(VALIDATOR.iter_errors(value), None):
        raise GalleryError("许可记录格式错误；拒绝处理及发布，请核对 permissions.schema.json。")
    return value["albums"]


def canonical_album(value):
    value = str(value).strip()
    if not re.fullmatch(r"[0-9]+", value) or int(value) < 1:
        raise GalleryError("相册编号必须是大于 0 的数字。")
    return str(int(value)).zfill(3)


def parse_scope(value):
    value = str(value).strip()
    if not re.fullmatch(r"(?:[0-4]+|[0-4](?:\s+[0-4])*)", value):
        raise GalleryError("许可范围只能由 0、1、2、3、4 组成，可连续或空格分隔。")
    digits = value.split() if re.search(r"\s", value) else list(value)
    selected = set(digits)
    if "0" in selected and len(selected) != 1:
        raise GalleryError("0（无公开许可范围）不得与其他选项同时使用。")
    if selected == {"0"}:
        return []
    return [SCOPE_OPTIONS[int(digit)] for digit in "1234" if digit in selected]


def meaningful_text(value):
    return isinstance(value, str) and any(character.isalpha() for character in value)


def parse_permission_input(value):
    fields = {"processingAllowed", "privateUploadAllowed", "redistributionVerified",
              "maintainerApproved", "scope", "evidence", "reviewer"}
    if not isinstance(value, dict) or set(value) != fields:
        raise GalleryError("许可登记输入字段缺失或包含未知字段。")
    for field in ("processingAllowed", "privateUploadAllowed", "redistributionVerified", "maintainerApproved"):
        if type(value[field]) is not bool:
            raise GalleryError(f"{field} 必须是 JSON 布尔值。")
    if not isinstance(value["scope"], str):
        raise GalleryError("scope 必须是数字选项文本。")
    parse_scope(value["scope"])
    if not isinstance(value["evidence"], str) or not value["evidence"].strip():
        raise GalleryError("evidence 不能为空。")
    for field, limit in (("reviewer", 256),):
        if not meaningful_text(value[field]) or len(value[field].strip()) > limit:
            raise GalleryError(f"{field} 必须包含实际文字内容且不超过 {limit} 个字符；拒绝纯数字占位值。")
    return {**value, "evidence": value["evidence"].strip(), "reviewer": value["reviewer"].strip()}


def permission_complete(record):
    return (isinstance(record, dict)
            and all(field in record for field in REQUIRED_FIELDS)
            and all(type(record[field]) is bool for field in REQUIRED_FIELDS[:4])
            and isinstance(record["scope"], list)
            and len(record["scope"]) == len(set(record["scope"]))
            and all(scope in SCOPE_OPTIONS.values() for scope in record["scope"])
            and isinstance(record["evidence"], str) and bool(record["evidence"].strip())
            and meaningful_text(record["reviewer"]) and bool(record["reviewer"].strip()))


def registration(album_id, source_text=None):
    # Read the maintained registration; do not duplicate its range in code.
    labels = set()
    text = (ROOT / "docs/RESOURCES.md").read_text(encoding="utf-8") if source_text is None else source_text
    for line in text.splitlines():
        match = re.fullmatch(r"\|\s*(\d+)(?:[–—-](\d+))?\s*\|\s*`([a-z_]+)`\s*\|", line)
        if match and int(match[1]) <= int(album_id) <= int(match[2] or match[1]):
            labels.add(match[3])
    if len(labels) > 1:
        raise GalleryError("来源登记存在冲突；拒绝处理及发布。")
    return next(iter(labels), None)


def permission_status(album_id, reference_id=None):
    album_id = canonical_album(album_id)
    records = validate_records(read_json(RECORDS))
    if reference_id is not None:
        number_gate(canonical_album(reference_id), records)
    number_gate(album_id, records)
    label = registration(album_id)
    if label is None:
        raise GalleryError("该编号没有来源登记；拒绝创建许可记录。")
    record = records.get(album_id, {})
    if record.get("label") and record["label"] != label:
        raise GalleryError("来源登记与独立记录中的标识冲突；拒绝许可登记。")
    return {"album": album_id, "label": label, "complete": permission_complete(record)}


def save_and_sync(github, album_id, values, reference_id=None, confirm_identity=False):
    from .storage import process_lock

    with process_lock(ROOT / ".gallery/permissions.lock"):
        return _save_and_sync_locked(github, album_id, values, reference_id, confirm_identity)


def _save_and_sync_locked(github, album_id, values, reference_id=None, confirm_identity=False):
    from .github import RemoteError

    album_id = canonical_album(album_id)
    if reference_id is not None and canonical_album(reference_id) != album_id and not confirm_identity:
        raise GalleryError("手动编号与文件名编号不同；须先核实真实资源身份。")
    local_document = read_json(RECORDS)
    local_records = validate_records(local_document)
    if reference_id is not None:
        number_gate(canonical_album(reference_id), local_records)
    number_gate(album_id, local_records)
    label = registration(album_id)
    if label is None:
        raise GalleryError("该编号没有来源登记；拒绝创建许可记录。")
    old_local = local_records.get(album_id)
    if old_local and old_local.get("label") and old_local["label"] != label:
        raise GalleryError("来源登记与独立记录中的标识冲突；拒绝许可登记。")
    scope = parse_scope(values["scope"])
    record = {
        "label": label,
        "processingAllowed": values["processingAllowed"],
        "privateUploadAllowed": values["privateUploadAllowed"],
        "redistributionVerified": values["redistributionVerified"],
        "maintainerApproved": values["maintainerApproved"],
        "scope": scope,
        "evidence": values["evidence"].strip(),
        "reviewer": values["reviewer"].strip(),
    }
    if not permission_complete(record):
        raise GalleryError("许可登记字段不完整或格式无效。")
    if old_local and old_local.get("denied"):
        raise GalleryError("该编号已登记为未授权，编号否决优先。")

    remote_document, remote_sha = github.get_file("catalog/permissions.json", "main")
    remote_records = validate_records(remote_document)
    remote_resources, _ = github.get_text("docs/RESOURCES.md", "main")
    remote_registration = registration(album_id, remote_resources)
    if remote_registration != label:
        raise GalleryError("远端来源登记已改变；停止保存，请重新核对资源身份。")
    if reference_id is not None:
        number_gate(canonical_album(reference_id), remote_records)
    number_gate(album_id, remote_records)
    old_remote = remote_records.get(album_id)
    if old_remote != old_local and old_remote != record:
        raise GalleryError("远端该相册许可记录已变更；保留本次输入，请核对后重试。")
    for other_id in set(local_records) | set(remote_records):
        if other_id != album_id and local_records.get(other_id) != remote_records.get(other_id):
            raise GalleryError("本地与远端其他相册许可记录不一致；已停止以避免覆盖，请先同步 main。")

    for attempt in range(4):
        remote_records[album_id] = record
        document = {"schemaVersion": 1, "albums": remote_records}
        validate_records(document)
        if old_remote == record:
            break
        try:
            github.put_file("catalog/permissions.json", document, "main", remote_sha,
                            "chore: update verified album permissions")
            break
        except RemoteError as error:
            if error.code not in (409, 422) or attempt == 3:
                raise
            remote_document, remote_sha = github.get_file("catalog/permissions.json", "main")
            remote_records = validate_records(remote_document)
            remote_resources, _ = github.get_text("docs/RESOURCES.md", "main")
            remote_registration = registration(album_id, remote_resources)
            if remote_registration != label:
                raise GalleryError("远端来源登记已改变；停止保存，请重新核对资源身份。") from None
            if reference_id is not None:
                number_gate(canonical_album(reference_id), remote_records)
            number_gate(album_id, remote_records)
            latest = remote_records.get(album_id)
            if latest != old_local and latest != record:
                raise GalleryError("远端该相册许可记录发生并发变更；保留本次输入，请核对后重试。") from None
            old_remote = latest
    else:
        raise GalleryError("许可记录同步冲突，请保留输入并稍后重试。")

    write_json(RECORDS, document)
    return {"album": album_id, "label": label, "saved": True, "synced": True}


def number_gate(album_id, records):
    if not re.fullmatch(r"[0-9]{3,}", album_id) or str(int(album_id)).zfill(3) != album_id:
        raise GalleryError("编号必须是规范数字编号，例如 001；禁止重新编号绕过权限。")
    number = int(album_id)
    if number < 1 or number >= 901:
        raise GalleryError("未授权隔离区：禁止修改资源及发布。")
    if number >= 501:
        raise GalleryError("保留编号区：禁止自动处理、分配及发布。")
    if records.get(album_id, {}).get("denied"):
        raise GalleryError("该编号已登记为未授权，编号否决优先。")


def decide(album_id, label=None, action="process", *, records=None, registrations=None):
    records = validate_records(read_json(RECORDS)) if records is None else validate_records({"schemaVersion": 1, "albums": records})
    number_gate(album_id, records)
    record = records.get(album_id, {})
    documented = registration(album_id, registrations)
    if documented and record.get("label") and documented != record["label"]:
        raise GalleryError("来源登记与独立记录中的标识冲突；不得重标记扩大许可。")
    registered = documented or record.get("label")
    if registered not in LABELS:
        raise GalleryError("来源标识未登记或未知；不能通过入口参数补出来源许可。")
    label = label if label is not None else registered
    if registered and label != registered:
        raise GalleryError("来源标识与原登记不一致；不得通过重标记改变许可范围。")
    if label not in LABELS:
        raise GalleryError("来源标识缺失或未知，默认拒绝。")
    if not record.get("evidence", "").strip() or not record.get("reviewer", "").strip():
        raise GalleryError("缺少独立许可依据或操作授权记录；标识本身不构成许可。")
    if action == "process":
        allowed = record.get("processingAllowed") is True
    elif action == "stage":
        allowed = record.get("processingAllowed") is True and record.get("privateUploadAllowed") is True
    elif action in ("publish", "archive"):
        allowed = label != "third_party_leakage" and {"original", "preview", "thumbnail"}.issubset(record.get("scope", []))
        if label in ("authorized", "public"):
            allowed = allowed and record.get("redistributionVerified") is True
        if action == "archive":
            allowed = allowed and "archive" in record.get("scope", [])
        if label in ("authorized", "synthetic"):
            allowed = allowed and record.get("maintainerApproved") is True
    else:
        raise GalleryError("未知权限操作。")
    if not allowed:
        raise GalleryError(f"{album_id} / {label} 未获准执行 {action}；请维护者核实相应许可及范围。")
    return {"album": album_id, "label": label, "action": action, "evidence": record["evidence"],
            "reviewer": record["reviewer"]}


def check_public(index, *, records=None, registrations=None):
    for album in index["albums"]:
        decide(album["id"], album["source"]["label"], "publish", records=records, registrations=registrations)


def audit(index):
    result = []
    for album in index["albums"]:
        try:
            decide(album["id"], album["source"]["label"], "publish")
            result.append({"album": album["id"], "publishAllowed": True})
        except GalleryError as error:
            result.append({"album": album["id"], "publishAllowed": False, "reason": str(error)})
    return result
