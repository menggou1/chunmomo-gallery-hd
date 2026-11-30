"""Shared, deny-by-default resource policy. Labels never grant a licence."""
import re
from pathlib import Path
from jsonschema import Draft202012Validator

from .storage import GalleryError, read_json

ROOT = Path(__file__).resolve().parents[1]
LABELS = ("third_party_leakage", "authorized", "synthetic", "public")
RECORDS = ROOT / "catalog/permissions.json"
VALIDATOR = Draft202012Validator(read_json(ROOT / "catalog/permissions.schema.json"))


def validate_records(value):
    if next(VALIDATOR.iter_errors(value), None):
        raise GalleryError("许可记录格式错误；拒绝处理及发布，请核对 permissions.schema.json。")
    return value["albums"]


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
