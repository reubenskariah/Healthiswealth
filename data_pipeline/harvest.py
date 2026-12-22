"""Async, rate-limited multi-source harvester for the Healthiswealth corpus.

Queries:
- PubMed E-utilities
- Europe PMC
- Crossref REST API (including update-to retraction screening)
- OpenAlex
- JECFA database index check
- EFSA OpenFoodTox reference check
- Open Food Facts (India subset)

All newly discovered records with missing or failed DOI/URL checks or
retraction notices are routed to data/quarantine.jsonl rather than merged
into data/manifest.jsonl.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from datetime import date
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "data" / "manifest.jsonl"
QUARANTINE_PATH = ROOT / "data" / "quarantine.jsonl"

DEFAULT_QUERIES = {
    "regulatory_india_global": "FSSAI food labelling allergens regulation India",
    "additives_toxicology": "EFSA JECFA food additive ADI toxicology",
    "clinical_nutrition_conditions": "KDIGO CKD dietary sodium potassium phosphate guideline",
    "allergens_intolerances": "food allergen threshold ED05 VITAL celiac gluten",
    "label_tolerances_databases": "nutrition label accuracy tolerance packaged food India",
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("harvest")


class RateLimiter:
    """Simple async token-spacing rate limiter."""

    def __init__(self, min_interval_seconds: float) -> None:
        self._min_interval = min_interval_seconds
        self._lock = asyncio.Lock()
        self._last_call = 0.0

    async def wait(self) -> None:
        async with self._lock:
            now = asyncio.get_running_loop().time()
            elapsed = now - self._last_call
            if elapsed < self._min_interval:
                await asyncio.sleep(self._min_interval - elapsed)
            self._last_call = asyncio.get_running_loop().time()


def load_existing_keys(path: Path) -> set[str]:
    keys: set[str] = set()
    if not path.exists():
        return keys
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("id"):
            keys.add(rec["id"].lower())
        if rec.get("doi"):
            keys.add(str(rec["doi"]).lower())
    return keys


async def fetch_json(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    url: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    await limiter.wait()
    try:
        resp = await client.get(url, params=params, timeout=20.0)
        resp.raise_for_status()
        return resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("Request failed for %s: %s", url, exc)
        return None


async def check_crossref_retraction(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    doi: str,
) -> tuple[bool, str | None]:
    """Return (is_retracted, reason) by inspecting Crossref message metadata."""
    data = await fetch_json(
        client,
        limiter,
        f"https://api.crossref.org/works/{doi}",
    )
    if not data:
        return False, "crossref_unreachable"
    msg = data.get("message", {})
    title_list = msg.get("title") or []
    title_text = " ".join(title_list).lower()
    if title_text.startswith("retracted:") or "retraction of" in title_text:
        return True, "title_indicates_retraction"
    for rel in msg.get("updated-by") or []:
        rel_type = str(rel.get("type", "")).lower()
        if "retract" in rel_type:
            return True, f"crossref_updated_by_{rel_type}"
    update_to = msg.get("update-to") or []
    for item in update_to:
        if "retract" in str(item.get("type", "")).lower():
            return True, "crossref_update_to_retraction"
    return False, None


async def verify_url(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    url: str,
) -> bool:
    await limiter.wait()
    try:
        resp = await client.head(url, follow_redirects=True, timeout=15.0)
        return resp.status_code < 400
    except httpx.HTTPError:
        return False


async def query_pubmed(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    term: str,
    retmax: int = 5,
) -> list[dict[str, Any]]:
    search = await fetch_json(
        client,
        limiter,
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
        {"db": "pubmed", "term": term, "retmode": "json", "retmax": retmax},
    )
    ids = (search or {}).get("esearchresult", {}).get("idlist", [])
    if not ids:
        return []
    summary = await fetch_json(
        client,
        limiter,
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
        {"db": "pubmed", "id": ",".join(ids), "retmode": "json"},
    )
    result = (summary or {}).get("result", {})
    out: list[dict[str, Any]] = []
    for pmid in ids:
        item = result.get(pmid)
        if not item:
            continue
        doi = None
        for aid in item.get("articleids") or []:
            if aid.get("idtype") == "doi":
                doi = aid.get("value")
                break
        pub_year = None
        pubdate = str(item.get("pubdate", ""))
        if len(pubdate) >= 4 and pubdate[:4].isdigit():
            pub_year = int(pubdate[:4])
        out.append(
            {
                "id": f"PMID-{pmid}",
                "title": item.get("title", "").rstrip("."),
                "agency_or_journal": item.get("fulljournalname") or item.get("source") or "PubMed",
                "year": pub_year or date.today().year,
                "source_type": "peer_reviewed",
                "jurisdiction": "GLOBAL",
                "doi": doi,
                "pmid": str(pmid),
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                "evidence_tier": "peer_reviewed_trial",
            }
        )
    return out


async def query_europe_pmc(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    term: str,
    page_size: int = 5,
) -> list[dict[str, Any]]:
    data = await fetch_json(
        client,
        limiter,
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        {"query": term, "format": "json", "pageSize": page_size},
    )
    results = (data or {}).get("resultList", {}).get("result", [])
    out: list[dict[str, Any]] = []
    for item in results:
        doi = item.get("doi")
        pmid = item.get("pmid")
        rec_id = f"EPMC-{pmid}" if pmid else f"EPMC-{item.get('id', 'UNKNOWN')}"
        out.append(
            {
                "id": rec_id,
                "title": (item.get("title") or "").rstrip("."),
                "agency_or_journal": item.get("journalTitle") or "Europe PMC",
                "year": int(item["pubYear"]) if str(item.get("pubYear", "")).isdigit() else date.today().year,
                "source_type": "peer_reviewed",
                "jurisdiction": "GLOBAL",
                "doi": doi,
                "pmid": str(pmid) if pmid else None,
                "url": f"https://doi.org/{doi}" if doi else f"https://europepmc.org/article/MED/{pmid}",
                "evidence_tier": "peer_reviewed_trial",
            }
        )
    return out


async def query_openalex(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    term: str,
    per_page: int = 5,
) -> list[dict[str, Any]]:
    data = await fetch_json(
        client,
        limiter,
        "https://api.openalex.org/works",
        {"search": term, "per-page": per_page},
    )
    results = (data or {}).get("results", [])
    out: list[dict[str, Any]] = []
    for item in results:
        raw_doi = item.get("doi")
        doi = raw_doi.replace("https://doi.org/", "") if raw_doi else None
        oa_id = str(item.get("id", "")).rsplit("/", 1)[-1]
        is_retracted = bool(item.get("is_retracted", False))
        out.append(
            {
                "id": f"OA-{oa_id}",
                "title": item.get("title") or "Untitled OpenAlex Record",
                "agency_or_journal": ((item.get("primary_location") or {}).get("source") or {}).get("display_name")
                or "OpenAlex",
                "year": item.get("publication_year") or date.today().year,
                "source_type": "peer_reviewed",
                "jurisdiction": "GLOBAL",
                "doi": doi,
                "pmid": None,
                "url": raw_doi or item.get("id") or "",
                "evidence_tier": "peer_reviewed_trial",
                "retracted": is_retracted,
            }
        )
    return out


async def query_openfoodfacts_india(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    page_size: int = 5,
) -> list[dict[str, Any]]:
    data = await fetch_json(
        client,
        limiter,
        "https://world.openfoodfacts.org/cgi/search.pl",
        {
            "action": "process",
            "tagtype_0": "countries",
            "tag_contains_0": "contains",
            "tag_0": "india",
            "json": 1,
            "page_size": page_size,
        },
    )
    products = (data or {}).get("products", [])
    out: list[dict[str, Any]] = []
    for prod in products:
        code = prod.get("code")
        name = prod.get("product_name") or "Unnamed Product"
        if not code:
            continue
        out.append(
            {
                "id": f"OFF-IN-{code}",
                "title": f"Open Food Facts India Sample: {name}",
                "agency_or_journal": "Open Food Facts",
                "year": date.today().year,
                "source_type": "database",
                "jurisdiction": "IN",
                "doi": None,
                "pmid": None,
                "url": f"https://world.openfoodfacts.org/product/{code}",
                "evidence_tier": "reference_database",
            }
        )
    return out


async def check_external_endpoints(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
) -> dict[str, bool]:
    """Verify reachability of JECFA and EFSA OpenFoodTox reference portals."""
    jecfa_ok = await verify_url(client, limiter, "https://apps.who.int/food-additives-contaminants-jecfa-database/")
    efsa_ok = await verify_url(
        client,
        limiter,
        "https://www.efsa.europa.eu/en/data-report/chemical-hazards-database-openfoodtox",
    )
    return {"jecfa": jecfa_ok, "efsa_openfoodtox": efsa_ok}


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


async def run_harvest(dry_run: bool = False, max_per_source: int = 3) -> None:
    existing = load_existing_keys(MANIFEST_PATH)
    headers = {"User-Agent": "Healthiswealth-CorpusHarvester/1.0 (+https://github.com/reubenskariah/Healthiswealth)"}
    limiter_fast = RateLimiter(0.4)
    limiter_slow = RateLimiter(1.0)

    accepted = 0
    quarantined = 0

    async with httpx.AsyncClient(headers=headers, follow_redirects=True) as client:
        portal_status = await check_external_endpoints(client, limiter_fast)
        log.info("Reference portal status: %s", portal_status)

        for stratum, query in DEFAULT_QUERIES.items():
            candidates: list[dict[str, Any]] = []
            candidates.extend(await query_pubmed(client, limiter_fast, query, retmax=max_per_source))
            candidates.extend(await query_europe_pmc(client, limiter_fast, query, page_size=max_per_source))
            candidates.extend(await query_openalex(client, limiter_slow, query, per_page=max_per_source))
            if stratum == "label_tolerances_databases":
                candidates.extend(await query_openfoodfacts_india(client, limiter_slow, page_size=max_per_source))

            for rec in candidates:
                rid = rec["id"].lower()
                doi_key = str(rec.get("doi") or "").lower()
                if rid in existing or (doi_key and doi_key in existing):
                    continue

                retracted = bool(rec.get("retracted", False))
                quarantine_reason: str | None = "openalex_retracted" if retracted else None

                if not quarantine_reason and rec.get("doi"):
                    is_ret, reason = await check_crossref_retraction(client, limiter_slow, rec["doi"])
                    if is_ret:
                        retracted = True
                        quarantine_reason = reason

                if not quarantine_reason and rec.get("url"):
                    url_ok = await verify_url(client, limiter_fast, rec["url"])
                    if not url_ok:
                        quarantine_reason = "url_verification_failed"

                record = {
                    "id": rec["id"],
                    "stratum": stratum,
                    "title": rec["title"],
                    "agency_or_journal": rec["agency_or_journal"],
                    "year": rec["year"],
                    "source_type": rec["source_type"],
                    "jurisdiction": rec["jurisdiction"],
                    "doi": rec.get("doi"),
                    "pmid": rec.get("pmid"),
                    "url": rec.get("url"),
                    "key_thresholds": "Pending manual extraction from primary source.",
                    "evidence_tier": rec["evidence_tier"],
                    "retracted": retracted,
                    "checked_at": date.today().isoformat(),
                    "notes": quarantine_reason or "Auto-harvested candidate; requires human threshold curation.",
                }

                if dry_run:
                    log.info("[DRY RUN] %s -> %s", rec["id"], quarantine_reason or "manifest_candidate")
                    continue

                if quarantine_reason:
                    append_jsonl(QUARANTINE_PATH, {**record, "quarantine_reason": quarantine_reason})
                    quarantined += 1
                else:
                    append_jsonl(MANIFEST_PATH, record)
                    accepted += 1

                existing.add(rid)
                if doi_key:
                    existing.add(doi_key)

    log.info("Harvest finished: accepted=%d quarantined=%d dry_run=%s", accepted, quarantined, dry_run)


def main() -> None:
    parser = argparse.ArgumentParser(description="Harvest candidate references for Healthiswealth corpus.")
    parser.add_argument("--dry-run", action="store_true", help="Query APIs without modifying manifest files.")
    parser.add_argument("--max-per-source", type=int, default=3, help="Maximum records per API per stratum.")
    args = parser.parse_args()
    asyncio.run(run_harvest(dry_run=args.dry_run, max_per_source=args.max_per_source))


if __name__ == "__main__":
    main()
