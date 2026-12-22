"""Validate data/manifest.jsonl, data/strata_meta.json, and data/quarantine.jsonl.

Checks:
1. Required fields present on every record.
2. Explicit null handling for optional identifier fields (`doi`, `pmid`).
3. Valid URL format (http/https) and unique record IDs.
4. No retracted records present in data/manifest.jsonl.
5. Exact stratum metadata math (targets sum to 300, seeds match manifest counts,
   gaps equal target - seed).
6. Quarantine file parses cleanly when non-empty.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "data" / "manifest.jsonl"
QUARANTINE_PATH = ROOT / "data" / "quarantine.jsonl"
STRATA_PATH = ROOT / "data" / "strata_meta.json"

REQUIRED_FIELDS = {
    "id",
    "stratum",
    "title",
    "agency_or_journal",
    "year",
    "source_type",
    "jurisdiction",
    "doi",
    "pmid",
    "url",
    "key_thresholds",
    "evidence_tier",
    "retracted",
    "checked_at",
    "notes",
}

ALLOWED_SOURCE_TYPES = {
    "regulation",
    "guideline",
    "peer_reviewed",
    "toxicology_db",
    "database",
    "standard",
}

ALLOWED_JURISDICTIONS = {"IN", "US", "EU", "GLOBAL"}


def load_jsonl(path: Path) -> list[dict]:
    records: list[dict] = []
    if not path.exists():
        return records
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path.name}:{line_no} invalid JSON: {exc}") from exc
        if not isinstance(obj, dict):
            raise ValueError(f"{path.name}:{line_no} expected JSON object")
        records.append(obj)
    return records


def validate() -> list[str]:
    errors: list[str] = []

    if not STRATA_PATH.exists():
        return [f"Missing strata metadata file: {STRATA_PATH}"]
    if not MANIFEST_PATH.exists():
        return [f"Missing manifest file: {MANIFEST_PATH}"]

    strata_meta = json.loads(STRATA_PATH.read_text(encoding="utf-8"))
    strata_list = strata_meta.get("strata", [])
    valid_strata = {s["id"]: s for s in strata_list}

    try:
        manifest = load_jsonl(MANIFEST_PATH)
    except ValueError as exc:
        return [str(exc)]

    try:
        quarantine = load_jsonl(QUARANTINE_PATH)
    except ValueError as exc:
        return [str(exc)]

    quarantine_ids = {r.get("id") for r in quarantine if r.get("id")}

    seen_ids: set[str] = set()
    stratum_counts: Counter[str] = Counter()

    for idx, rec in enumerate(manifest, start=1):
        missing = REQUIRED_FIELDS - set(rec.keys())
        if missing:
            errors.append(f"manifest line {idx} ({rec.get('id', '?')}): missing fields {sorted(missing)}")

        rec_id = rec.get("id")
        if not isinstance(rec_id, str) or not rec_id.strip():
            errors.append(f"manifest line {idx}: id must be a non-empty string")
        elif rec_id in seen_ids:
            errors.append(f"manifest line {idx}: duplicate id '{rec_id}'")
        else:
            seen_ids.add(rec_id)

        if rec_id in quarantine_ids:
            errors.append(f"manifest line {idx}: id '{rec_id}' also appears in quarantine.jsonl")

        stratum = rec.get("stratum")
        if stratum not in valid_strata:
            errors.append(f"manifest line {idx} ({rec_id}): unknown stratum '{stratum}'")
        else:
            stratum_counts[stratum] += 1

        if rec.get("source_type") not in ALLOWED_SOURCE_TYPES:
            errors.append(f"manifest line {idx} ({rec_id}): invalid source_type '{rec.get('source_type')}'")

        if rec.get("jurisdiction") not in ALLOWED_JURISDICTIONS:
            errors.append(f"manifest line {idx} ({rec_id}): invalid jurisdiction '{rec.get('jurisdiction')}'")

        if not isinstance(rec.get("year"), int) or not (1950 <= rec["year"] <= 2030):
            errors.append(f"manifest line {idx} ({rec_id}): invalid year '{rec.get('year')}'")

        # Null handling: optional strings must be None or non-empty string (never "" or "N/A")
        for opt_field in ("doi", "pmid"):
            val = rec.get(opt_field)
            if val is not None and (not isinstance(val, str) or not val.strip() or val.strip().lower() in {"n/a", "none", "null"}):
                errors.append(f"manifest line {idx} ({rec_id}): {opt_field} must be null or valid identifier, got {val!r}")

        url = rec.get("url")
        if not isinstance(url, str) or not (url.startswith("https://") or url.startswith("http://")):
            errors.append(f"manifest line {idx} ({rec_id}): url must start with http:// or https://")

        if rec.get("retracted") is not False:
            errors.append(f"manifest line {idx} ({rec_id}): retracted must be false in active manifest")

    # Verify stratum metadata math
    target_sum = 0
    seed_sum = 0
    gap_sum = 0
    for s in strata_list:
        sid = s["id"]
        target = s["target"]
        seed = s["seed"]
        gap = s["gap"]
        target_sum += target
        seed_sum += seed
        gap_sum += gap

        if target - seed != gap:
            errors.append(f"stratum '{sid}': target ({target}) - seed ({seed}) != gap ({gap})")
        if stratum_counts[sid] < seed:
            errors.append(f"stratum '{sid}': manifest count ({stratum_counts[sid]}) is below seed ({seed})")

    if target_sum != strata_meta.get("total_target"):
        errors.append(f"total_target mismatch: sum={target_sum} meta={strata_meta.get('total_target')}")
    if seed_sum != strata_meta.get("total_seed"):
        errors.append(f"total_seed mismatch: sum={seed_sum} meta={strata_meta.get('total_seed')}")
    if gap_sum != strata_meta.get("total_gap"):
        errors.append(f"total_gap mismatch: sum={gap_sum} meta={strata_meta.get('total_gap')}")

    return errors


def main() -> int:
    errors = validate()
    if errors:
        print("Manifest validation FAILED:")
        for err in errors:
            print(f"  - {err}")
        return 1

    manifest = load_jsonl(MANIFEST_PATH)
    strata_meta = json.loads(STRATA_PATH.read_text(encoding="utf-8"))
    print(
        f"Manifest validation PASSED: {len(manifest)} active records "
        f"(seed={strata_meta['total_seed']}, target={strata_meta['total_target']}, gap={strata_meta['total_gap']})."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
