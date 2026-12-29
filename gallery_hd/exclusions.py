"""Content exclusions. Only fingerprints are committed; source samples stay private."""
import math
import re
from pathlib import Path

from PIL import Image, ImageOps

from .image_policy import static_image
from .adjacent import compare, expected_count, resolve
from .catalog import ROOT
from .storage import GalleryError, exclusive, file_digest, read_json, write_json

DEFAULT_RULES = ROOT / "filters/exclusions.json"
HEX = re.compile(r"[0-9a-f]{64}")


def fingerprint(path, budget=None, snapshots=None, relative_path=None):
    size, sha = file_digest(path, budget)
    with static_image(path, relative_path or path.name) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
        if snapshots is not None:
            snapshot = image.convert("L").resize((256, 256), Image.Resampling.LANCZOS)
            snapshot.info["aspect"] = image.width / image.height
            snapshots.append(snapshot)
        gray = image.convert("L").resize((17, 16), Image.Resampling.LANCZOS)
        values = list(gray.get_flattened_data())
        difference = [values[y * 17 + x] > values[y * 17 + x + 1] for y in range(16) for x in range(16)]
        values = list(image.convert("L").resize((16, 16), Image.Resampling.LANCZOS).get_flattened_data())
        mean = sum(values) / len(values)
        average = [value > mean for value in values]
        colors = list(image.resize((4, 4), Image.Resampling.LANCZOS).get_flattened_data())
        def bits(items):
            return f"{int(''.join('1' if bit else '0' for bit in items), 2):064x}"
        return {"sha256": sha, "bytes": size, "dhash": bits(difference), "ahash": bits(average),
                "format": source.format, "width": source.width, "height": source.height,
                "frames": getattr(source, "n_frames", 1),
                "colors": [v for pixel in colors for v in pixel]}


class Exclusions:
    def __init__(self, path=DEFAULT_RULES):
        self.config = read_json(path)
        self.rules_digest = file_digest(path)[1]
        rules = self.config.get("rules")
        decisions = self.config.get("decisions", {})
        if self.config.get("schemaVersion") != 1 or not isinstance(rules, list) or not isinstance(decisions, dict):
            raise GalleryError("排除规则格式无效。")
        seen = set()
        for rule in rules:
            if not isinstance(rule.get("id"), str) or not rule["id"] or rule["id"] in seen:
                raise GalleryError("排除规则 ID 为空或重复。")
            seen.add(rule["id"])
            for name in ("sha256", "dhash", "ahash"):
                if not HEX.fullmatch(rule.get(name, "")):
                    raise GalleryError("排除规则哈希无效。")
            colors = rule.get("colors")
            if not isinstance(colors, list) or len(colors) != 48 or any(type(v) is not int or not 0 <= v <= 255 for v in colors):
                raise GalleryError("排除规则颜色指纹无效。")
        if any(not HEX.fullmatch(key) or value not in ("include", "exclude") for key, value in decisions.items()):
            raise GalleryError("人工决定须以 SHA-256 为键，值为 include 或 exclude。")
        hidden = self.config.get("hiddenOriginals", {})
        if not isinstance(hidden, dict) or any(
            not re.fullmatch(r"[0-9]{3,}", album) or not isinstance(sha, str) or not HEX.fullmatch(sha)
            for album, sha in hidden.items()
        ):
            raise GalleryError("历史展示排除须使用相册编号和原图 SHA-256。")
        self.rules, self.decisions = rules, decisions

    def match(self, feature):
        sha = feature["sha256"]
        if sha in self.decisions:
            decision = self.decisions[sha]
            return {"action": "keep" if decision == "include" else "exclude", "method": "manual-sha256", "confidence": 1.0}
        review = None
        for rule in self.rules:
            common = {"rule": rule["id"]}
            if sha == rule["sha256"]:
                return {**common, "action": "exclude", "method": "sha256", "confidence": 1.0}
            dh = (int(feature["dhash"], 16) ^ int(rule["dhash"], 16)).bit_count()
            ah = (int(feature["ahash"], 16) ^ int(rule["ahash"], 16)).bit_count()
            color = math.sqrt(sum((a-b)**2 for a,b in zip(feature["colors"], rule["colors"])) / 48) / 255
            evidence = {**common, "method": "dhash256+ahash256+color", "dhashDistance": dh, "ahashDistance": ah,
                        "colorRMSE": round(color, 6)}
            # Fixed conservative limits; confidence is an evidence score, not a probability.
            if dh <= 8 and ah <= 8 and color <= 0.035:
                return {**evidence, "action": "exclude", "confidence": round(1 - max(dh/256, ah/256, color), 6)}
            if dh <= 32 and ah <= 32 and color <= 0.12:
                candidate = {**evidence, "action": "review", "confidence": round(1 - max(dh/256, ah/256, color), 6)}
                if review is None or candidate["confidence"] > review["confidence"]:
                    review = candidate
        return review or {"action": "keep", "method": "no-match", "confidence": 0.0}

    def scan(self, entries, budget=None, *, adjacent=True):
        entries = list(entries)
        expected = expected_count(entries) if adjacent else None
        records, candidates, snapshots = [], [], []
        if budget:
            budget.progress.phase("扫描图片过滤规则")
        for number, entry in enumerate(entries):
            parts, path, _ = entry
            if budget:
                budget.check()
                budget.progress.update(number, len(entries), name="/".join(parts))
            feature = fingerprint(path, budget, snapshots if adjacent else None, "/".join(parts))
            result = {"path": str(path), "relativePath": "/".join(parts), "sha256": feature["sha256"],
                      **{key: feature[key] for key in ("format", "width", "height", "frames")}, **self.match(feature)}
            records.append(result)
            if adjacent and len(snapshots) == 2:
                if records[-2]["action"] == result["action"] == "keep":
                    pair = compare(snapshots[0], snapshots[1], records[-2]["relativePath"], result["relativePath"])
                    if pair is not None:
                        candidates.append({"first": len(records) - 1, "second": len(records), **pair})
                snapshots.pop(0).close()
        if snapshots:
            snapshots[0].close()
        if adjacent:
            resolve(records, expected, candidates)
        if budget:
            budget.progress.update(len(entries), len(entries))
        kept = [entry for entry, record in zip(entries, records, strict=True) if record["action"] == "keep"]
        report = {"schemaVersion": 1, "rulesSHA256": self.rules_digest, "scanned": len(records),
                  "excluded": sum(r["action"] == "exclude" for r in records),
                  "review": sum(r["action"] == "review" for r in records), "kept": len(kept), "records": records,
                  "expected": expected, "countMismatch": expected is not None and expected != len(kept),
                  "adjacentCandidates": candidates}
        return kept, report


def add_rule(sample, rule_id, path=DEFAULT_RULES):
    with exclusive(path.with_suffix(path.suffix + ".lock")):
        exclusions = Exclusions(path)
        if not rule_id.strip() or any(rule["id"] == rule_id for rule in exclusions.rules):
            raise GalleryError("排除规则 ID 为空或已存在；请使用唯一 ID。")
        feature = fingerprint(sample)
        exclusions.config["rules"].append({"id": rule_id, **{k: v for k, v in feature.items() if k != "bytes"}})
        write_json(path, exclusions.config)
    return {"added": rule_id, "sha256": feature["sha256"]}


def check_index(index, report):
    from .catalog import source_identity

    forbidden = {r["sha256"] for r in report["records"] if r["action"] in ("exclude", "review")}
    matches = [{"album": album["id"], "name": photo["name"], "sha256": photo["variants"]["original"]["sha256"]}
               for album in index["albums"] for photo in album["photos"]
               if source_identity(photo) in forbidden or photo["variants"]["original"]["sha256"] in forbidden]
    if matches:
        raise GalleryError(f"索引包含 {len(matches)} 张排除或待确认图片：" + ", ".join(m["name"] for m in matches))
    return {"filterIndexClean": True, "checkedFingerprints": len(forbidden)}
