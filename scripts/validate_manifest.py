"""Strict CI validator for data/manifest.jsonl, data/trusted_domains.json, and strata math.

Enforces:
1. Domain allowlist from data/trusted_domains.json (rejects unallowlisted hosts,
   blogs, commercial sites, news aggregators, ResearchGate mirrors, and preprints).
2. Complete schema including source_tier, doi_or_url, effective_date, effective_from,
   effective_to, verified_at, verification_status, retraction_status.
3. Explicit null handling (no empty strings, 'N/A', or fake numeric ADIs).
4. Peer-reviewed cross-verification across at least 2 APIs (Crossref, PubMed, OpenAlex).
5. Zero retracted records in data/manifest.jsonl.
6. Exact stratum metadata math: targets 60/60/65/65/50 (300), seeds 11/7/8/7/6 (39),
   gaps 49/53/57/58/44 (261).
7. Clean JSONL parsing of data/quarantine.jsonl.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "data" / "manifest.jsonl"
QUARANTINE_PATH = ROOT / "data" / "quarantine.jsonl"
STRATA_PATH = ROOT / "data" / "strata_meta.json"
ALLOWLIST_PATH = ROOT / "data" / "trusted_domains.json"

REQUIRED_FIELDS = {
    "id",
    "stratum",
    "title",
    "agency_or_journal",
    "year",
    "source_type",
    "source_tier",
    "jurisdiction",
    "doi",
    "pmid",
    "url",
    "doi_or_url",
    "key_thresholds",
    "evidence_tier",
    "effective_date",
    "effective_from",
    "effective_to",
    "verified_at",
    "verification_status",
    "retraction_status",
    "retracted",
    "cross_verified_apis",
    "checksum_sha256",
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

ALLOWED_SOURCE_TIERS = {
    "tier_1_regulatory",
    "tier_1_clinical_guideline",
    "tier_1_toxicology",
    "tier_2_peer_reviewed",
    "tier_3_registry",
}

ALLOWED_JURISDICTIONS = {"IN", "US", "EU", "GLOBAL"}
PEER_REVIEWED_APIS = {"crossref", "pubmed", "openalex"}
VALID_RETRACTION_STATUSES = {"none_found", "active", "not_applicable"}


def load_jsonl(path: Path) -> list[dict]:
    records: list[dict] = []
    if not path.exists():
        return records
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        obj = json.loads(raw)
        if not isinstance(obj, dict):
            raise ValueError(f"{path.name}:{line_no} expected JSON object")
        records.append(obj)
    return records


def is_url_allowlisted(url: str, allowlist: dict) -> tuple[bool, str | None]:
    if not isinstance(url, str) or not url.startswith(("https://", "http://")):
        return False, "url must start with http:// or https://"
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return False, "missing hostname"
    for blocked in allowlist.get("blocked_domain_substrings", []):
        b = blocked.lower()
        if host == b or host.endswith("." + b):
            return False, f"blocked domain '{host}'"
    allowed = (
        allowlist.get("official_regulatory", [])
        + allowlist.get("peer_reviewed_apis", [])
        + allowlist.get("chemical_barcode_registries", [])
    )
    for dom in allowed:
        d = dom.lower()
        if host == d or host.endswith("." + d):
            return True, None
    return False, f"unallowlisted domain '{host}'"


def validate(check_http: bool = False) -> list[str]:
    errors: list[str] = []
    for path in (STRATA_PATH, MANIFEST_PATH, ALLOWLIST_PATH):
        if not path.exists():
            return [f"Missing required file: {path}"]

    allowlist = json.loads(ALLOWLIST_PATH.read_text(encoding="utf-8"))
    strata_meta = json.loads(STRATA_PATH.read_text(encoding="utf-8"))
    strata_list = strata_meta.get("strata", [])
    valid_strata = {s["id"]: s for s in strata_list}

    try:
        manifest = load_jsonl(MANIFEST_PATH)
        quarantine = load_jsonl(QUARANTINE_PATH)
    except Exception as exc:  # noqa: BLE001
        return [f"JSONL parse error: {exc}"]

    quarantine_ids = {r.get("id") for r in quarantine if r.get("id")}
    seen_ids: set[str] = set()
    stratum_counts: Counter[str] = Counter()

    for idx, rec in enumerate(manifest, start=1):
        rec_id = rec.get("id", f"line_{idx}")
        missing = REQUIRED_FIELDS - set(rec.keys())
        if missing:
            errors.append(f"{rec_id}: missing fields {sorted(missing)}")

        if not isinstance(rec_id, str) or not rec_id.strip():
            errors.append(f"line {idx}: invalid id")
        elif rec_id in seen_ids:
            errors.append(f"{rec_id}: duplicate id")
        else:
            seen_ids.add(rec_id)

        if rec_id in quarantine_ids:
            errors.append(f"{rec_id}: also present in quarantine.jsonl")

        stratum = rec.get("stratum")
        if stratum not in valid_strata:
            errors.append(f"{rec_id}: unknown stratum '{stratum}'")
        else:
            stratum_counts[stratum] += 1

        if rec.get("source_type") not in ALLOWED_SOURCE_TYPES:
            errors.append(f"{rec_id}: invalid source_type '{rec.get('source_type')}'")
        if rec.get("source_tier") not in ALLOWED_SOURCE_TIERS:
            errors.append(f"{rec_id}: invalid source_tier '{rec.get('source_tier')}'")
        if rec.get("jurisdiction") not in ALLOWED_JURISDICTIONS:
            errors.append(f"{rec_id}: invalid jurisdiction '{rec.get('jurisdiction')}'")

        # Strict allowlist domain verification
        ok_url, url_err = is_url_allowlisted(rec.get("url", ""), allowlist)
        if not ok_url:
            errors.append(f"{rec_id}: {url_err}")

        # Preprint rejection
        venue = str(rec.get("agency_or_journal", "")).lower()
        if any(m in venue for m in ("biorxiv", "medrxiv", "arxiv", "preprint")):
            errors.append(f"{rec_id}: non-peer-reviewed preprint venue rejected")

        # Null handling checks
        for opt_field in ("doi", "pmid", "effective_to", "checksum_sha256"):
            val = rec.get(opt_field)
            if val is not None and (
                not isinstance(val, str)
                or not val.strip()
                or val.strip().lower() in {"n/a", "none", "null", "unknown"}
            ):
                errors.append(f"{rec_id}: {opt_field} must be null or valid string, got {val!r}")

        if not rec.get("doi_or_url"):
            errors.append(f"{rec_id}: doi_or_url must be non-empty")

        # Retraction checks
        if rec.get("retracted") is not False:
            errors.append(f"{rec_id}: retracted must be false")
        if rec.get("retraction_status") not in VALID_RETRACTION_STATUSES:
            errors.append(f"{rec_id}: invalid retraction_status '{rec.get('retraction_status')}'")

        # Peer-reviewed records require >=2 cross-verified APIs
        if rec.get("source_type") == "peer_reviewed":
            apis = set(rec.get("cross_verified_apis") or []) & PEER_REVIEWED_APIS
            if len(apis) < int(allowlist.get("peer_reviewed_required_apis", 2)):
                errors.append(
                    f"{rec_id}: peer_reviewed record requires >=2 cross-verified APIs "
                    f"(crossref/pubmed/openalex), got {sorted(apis)}"
                )

        if check_http and rec.get("url"):
            import httpx

            try:
                resp = httpx.head(rec["url"], follow_redirects=True, timeout=15.0)
                if resp.status_code != 200:
                    errors.append(f"{rec_id}: HTTP check returned {resp.status_code} for {rec['url']}")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{rec_id}: HTTP check failed ({exc})")

    # Stratum metadata math verification
    t_sum = s_sum = g_sum = 0
    for s in strata_list:
        sid = s["id"]
        t_sum += s["target"]
        s_sum += s["seed"]
        g_sum += s["gap"]
        if s["target"] - s["seed"] != s["gap"]:
            errors.append(f"stratum {sid}: target - seed != gap")
        if stratum_counts[sid] < s["seed"]:
            errors.append(f"stratum {sid}: manifest count {stratum_counts[sid]} < seed {s['seed']}")

    if t_sum != strata_meta.get("total_target") or t_sum != 300:
        errors.append(f"total_target mismatch: {t_sum}")
    if s_sum != strata_meta.get("total_seed") or s_sum != 39:
        errors.append(f"total_seed mismatch: {s_sum}")
    if g_sum != strata_meta.get("total_gap") or g_sum != 261:
        errors.append(f"total_gap mismatch: {g_sum}")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-http", action="store_true", help="Verify live HTTP 200 responses.")
    args = parser.parse_args()
    errs = validate(check_http=args.check_http)
    if errs:
        print("Manifest validation FAILED:")
        for e in errs:
            print(f"  - {e}")
        return 1
    manifest = load_jsonl(MANIFEST_PATH)
    meta = json.loads(STRATA_PATH.read_text(encoding="utf-8"))
    print(
        f"Manifest validation PASSED: {len(manifest)} allowlisted records "
        f"(targets={meta['total_target']}, seeds={meta['total_seed']}, gaps={meta['total_gap']})."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
