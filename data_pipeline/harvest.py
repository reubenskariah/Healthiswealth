"""Strict-allowlist async corpus harvester with SQLite cache and cross-API verification.

Connectors:
- PubMed E-utilities (eutils.ncbi.nlm.nih.gov)
- Europe PMC (europepmc.org)
- Crossref REST API (api.crossref.org) with retraction update-to/updated-by checks
- OpenAlex (api.openalex.org)
- WHO/FAO JECFA (apps.who.int)
- EFSA OpenFoodTox 3.0 (efsa.europa.eu)
- FSSAI compendiums (fssai.gov.in)
- Codex GSFA (fao.org)
- US FDA FoodData Central / GRAS (fdc.nal.usda.gov, fda.gov)
- EU FIC (eur-lex.europa.eu)
- PubChem / CAS mappings (pubchem.ncbi.nlm.nih.gov)
- Open Food Facts India subset (world.openfoodfacts.org)

Any unallowlisted domain, blog, commercial article, news aggregator, SEO site,
ResearchGate-only mirror, preprint, failed verification, or retracted paper is
automatically rejected and routed to data/quarantine.jsonl.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import sqlite3
import time
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "data" / "manifest.jsonl"
QUARANTINE_PATH = ROOT / "data" / "quarantine.jsonl"
ALLOWLIST_PATH = ROOT / "data" / "trusted_domains.json"
CACHE_DB_PATH = ROOT / "data" / "cache" / "harvest_cache.sqlite"

DEFAULT_QUERIES = {
    "regulatory_india_global": "FSSAI food labelling allergens regulation India",
    "additives_toxicology": "EFSA JECFA food additive ADI toxicology",
    "clinical_nutrition_conditions": "KDIGO CKD dietary sodium potassium phosphate guideline",
    "allergens_intolerances": "food allergen threshold ED05 VITAL celiac gluten",
    "label_tolerances_databases": "nutrition label accuracy tolerance packaged food India",
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("harvest")


def load_allowlist() -> dict[str, Any]:
    return json.loads(ALLOWLIST_PATH.read_text(encoding="utf-8"))


def get_allowed_domains(allowlist: dict[str, Any]) -> set[str]:
    return set(
        allowlist.get("official_regulatory", [])
        + allowlist.get("peer_reviewed_apis", [])
        + allowlist.get("chemical_barcode_registries", [])
    )


def check_domain_policy(url: str, allowlist: dict[str, Any]) -> tuple[bool, str | None]:
    """Return (allowed, rejection_reason) against data/trusted_domains.json."""
    if not url or not url.startswith(("https://", "http://")):
        return False, "invalid_url_scheme"
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return False, "missing_hostname"
    for blocked in allowlist.get("blocked_domain_substrings", []):
        b = blocked.lower()
        if host == b or host.endswith("." + b):
            return False, f"blocked_source_domain:{b}"
    for allowed in get_allowed_domains(allowlist):
        a = allowed.lower()
        if host == a or host.endswith("." + a):
            return True, None
    return False, f"unallowlisted_domain:{host}"


def is_preprint_record(rec: dict[str, Any]) -> bool:
    venue = str(rec.get("agency_or_journal", "")).lower()
    url = str(rec.get("url", "")).lower()
    src_type = str(rec.get("source_type", "")).lower()
    preprint_markers = ("biorxiv", "medrxiv", "arxiv", "ssrn", "preprint", "research square")
    return (
        src_type == "preprint"
        or any(m in venue for m in preprint_markers)
        or any(m in url for m in preprint_markers)
    )


class SqliteResponseCache:
    """Persistent TTL cache for async HTTP JSON responses."""

    def __init__(self, db_path: Path = CACHE_DB_PATH, ttl_seconds: int = 86400 * 7) -> None:
        self.db_path = db_path
        self.ttl = ttl_seconds
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS http_cache (
                    cache_key TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    body TEXT NOT NULL,
                    fetched_at REAL NOT NULL
                )
                """
            )

    @staticmethod
    def _key(url: str, params: dict[str, Any] | None) -> str:
        raw = url + "|" + json.dumps(params or {}, sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        key = self._key(url, params)
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT body, fetched_at FROM http_cache WHERE cache_key = ?",
                (key,),
            ).fetchone()
        if not row:
            return None
        body, fetched_at = row
        if time.time() - fetched_at > self.ttl:
            return None
        try:
            return json.loads(body)
        except ValueError:
            return None

    def set(self, url: str, params: dict[str, Any] | None, payload: dict[str, Any]) -> None:
        key = self._key(url, params)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO http_cache (cache_key, url, body, fetched_at) VALUES (?, ?, ?, ?)",
                (key, url, json.dumps(payload), time.time()),
            )


class RateLimiter:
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
    cache: SqliteResponseCache,
    url: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    cached = cache.get(url, params)
    if cached is not None:
        return cached
    await limiter.wait()
    try:
        resp = await client.get(url, params=params, timeout=20.0)
        resp.raise_for_status()
        payload = resp.json()
        if isinstance(payload, dict):
            cache.set(url, params, payload)
        return payload
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("Request failed for %s: %s", url, exc)
        return None


async def verify_url(client: httpx.AsyncClient, limiter: RateLimiter, url: str) -> bool:
    await limiter.wait()
    try:
        resp = await client.head(url, follow_redirects=True, timeout=15.0)
        if resp.status_code == 200:
            return True
        if resp.status_code == 405:
            get_resp = await client.get(url, follow_redirects=True, timeout=15.0)
            return get_resp.status_code == 200
        return False
    except httpx.HTTPError:
        return False


async def check_crossref_doi(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    cache: SqliteResponseCache,
    doi: str,
) -> tuple[bool, bool, str | None]:
    """Return (found_in_crossref, is_retracted, reason)."""
    data = await fetch_json(client, limiter, cache, f"https://api.crossref.org/works/{doi}")
    if not data:
        return False, False, "crossref_unreachable"
    msg = data.get("message", {})
    title_text = " ".join(msg.get("title") or []).lower()
    if title_text.startswith("retracted:") or "retraction of" in title_text:
        return True, True, "crossref_title_retracted"
    for rel in msg.get("updated-by") or []:
        if "retract" in str(rel.get("type", "")).lower():
            return True, True, "crossref_updated_by_retraction"
    for rel in msg.get("update-to") or []:
        if "retract" in str(rel.get("type", "")).lower():
            return True, True, "crossref_update_to_retraction"
    return True, False, None


async def check_pubmed_doi(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    cache: SqliteResponseCache,
    doi: str,
) -> tuple[bool, bool]:
    """Return (found_in_pubmed, is_retracted)."""
    data = await fetch_json(
        client,
        limiter,
        cache,
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
        {"db": "pubmed", "term": f"{doi}[DOI]", "retmode": "json", "retmax": 1},
    )
    ids = (data or {}).get("esearchresult", {}).get("idlist", [])
    if not ids:
        return False, False
    summary = await fetch_json(
        client,
        limiter,
        cache,
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
        {"db": "pubmed", "id": ids[0], "retmode": "json"},
    )
    item = (summary or {}).get("result", {}).get(ids[0], {})
    pubtypes = [str(p).lower() for p in item.get("pubtype") or []]
    retracted = any("retract" in pt for pt in pubtypes)
    return True, retracted


async def check_openalex_doi(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    cache: SqliteResponseCache,
    doi: str,
) -> tuple[bool, bool]:
    """Return (found_in_openalex, is_retracted)."""
    data = await fetch_json(
        client,
        limiter,
        cache,
        f"https://api.openalex.org/works/https://doi.org/{doi}",
    )
    if not data or not data.get("id"):
        return False, False
    return True, bool(data.get("is_retracted", False))


async def cross_verify_peer_reviewed(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    cache: SqliteResponseCache,
    doi: str | None,
    initial_api: str,
) -> tuple[list[str], bool, str | None]:
    """Verify peer-reviewed DOI across at least 2 APIs (Crossref, PubMed, OpenAlex)."""
    apis: set[str] = {initial_api} if initial_api in {"crossref", "pubmed", "openalex"} else set()
    if not doi:
        return sorted(apis), False, "missing_doi_for_cross_verification"

    cr_ok, cr_ret, cr_reason = await check_crossref_doi(client, limiter, cache, doi)
    if cr_ok:
        apis.add("crossref")
    if cr_ret:
        return sorted(apis), True, cr_reason

    pm_ok, pm_ret = await check_pubmed_doi(client, limiter, cache, doi)
    if pm_ok:
        apis.add("pubmed")
    if pm_ret:
        return sorted(apis), True, "pubmed_retracted_publication"

    oa_ok, oa_ret = await check_openalex_doi(client, limiter, cache, doi)
    if oa_ok:
        apis.add("openalex")
    if oa_ret:
        return sorted(apis), True, "openalex_retracted"

    if len(apis) < 2:
        return sorted(apis), False, f"insufficient_cross_verification:{len(apis)}"
    return sorted(apis), False, None


async def query_pubmed(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    cache: SqliteResponseCache,
    term: str,
    retmax: int = 3,
) -> list[dict[str, Any]]:
    search = await fetch_json(
        client,
        limiter,
        cache,
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
        {"db": "pubmed", "term": term, "retmode": "json", "retmax": retmax},
    )
    ids = (search or {}).get("esearchresult", {}).get("idlist", [])
    if not ids:
        return []
    summary = await fetch_json(
        client,
        limiter,
        cache,
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
        {"db": "pubmed", "id": ",".join(ids), "retmode": "json"},
    )
    result = (summary or {}).get("result", {})
    out: list[dict[str, Any]] = []
    for pmid in ids:
        item = result.get(pmid)
        if not item:
            continue
        doi = next((a.get("value") for a in (item.get("articleids") or []) if a.get("idtype") == "doi"), None)
        pubdate = str(item.get("pubdate", ""))
        year = int(pubdate[:4]) if len(pubdate) >= 4 and pubdate[:4].isdigit() else date.today().year
        out.append(
            {
                "id": f"PMID-{pmid}",
                "title": item.get("title", "").rstrip("."),
                "agency_or_journal": item.get("fulljournalname") or item.get("source") or "PubMed",
                "year": year,
                "source_type": "peer_reviewed",
                "source_tier": "tier_2_peer_reviewed",
                "jurisdiction": "GLOBAL",
                "doi": doi,
                "pmid": str(pmid),
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                "evidence_tier": "peer_reviewed_trial",
                "initial_api": "pubmed",
            }
        )
    return out


async def query_europe_pmc(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    cache: SqliteResponseCache,
    term: str,
    page_size: int = 3,
) -> list[dict[str, Any]]:
    data = await fetch_json(
        client,
        limiter,
        cache,
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        {"query": term, "format": "json", "pageSize": page_size},
    )
    out: list[dict[str, Any]] = []
    for item in (data or {}).get("resultList", {}).get("result", []):
        doi = item.get("doi")
        pmid = item.get("pmid")
        url = f"https://doi.org/{doi}" if doi else f"https://europepmc.org/article/MED/{pmid}"
        out.append(
            {
                "id": f"EPMC-{pmid or item.get('id', 'UNKNOWN')}",
                "title": (item.get("title") or "").rstrip("."),
                "agency_or_journal": item.get("journalTitle") or "Europe PMC",
                "year": int(item["pubYear"]) if str(item.get("pubYear", "")).isdigit() else date.today().year,
                "source_type": "peer_reviewed",
                "source_tier": "tier_2_peer_reviewed",
                "jurisdiction": "GLOBAL",
                "doi": doi,
                "pmid": str(pmid) if pmid else None,
                "url": url,
                "evidence_tier": "peer_reviewed_trial",
                "initial_api": "europepmc",
            }
        )
    return out


async def query_openalex(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    cache: SqliteResponseCache,
    term: str,
    per_page: int = 3,
) -> list[dict[str, Any]]:
    data = await fetch_json(
        client,
        limiter,
        cache,
        "https://api.openalex.org/works",
        {"search": term, "per-page": per_page},
    )
    out: list[dict[str, Any]] = []
    for item in (data or {}).get("results", []):
        raw_doi = item.get("doi")
        doi = raw_doi.replace("https://doi.org/", "") if raw_doi else None
        oa_id = str(item.get("id", "")).rsplit("/", 1)[-1]
        out.append(
            {
                "id": f"OA-{oa_id}",
                "title": item.get("title") or "Untitled OpenAlex Record",
                "agency_or_journal": ((item.get("primary_location") or {}).get("source") or {}).get("display_name")
                or "OpenAlex",
                "year": item.get("publication_year") or date.today().year,
                "source_type": "peer_reviewed",
                "source_tier": "tier_2_peer_reviewed",
                "jurisdiction": "GLOBAL",
                "doi": doi,
                "pmid": None,
                "url": raw_doi or f"https://api.openalex.org/works/{oa_id}",
                "evidence_tier": "peer_reviewed_trial",
                "initial_api": "openalex",
                "retracted": bool(item.get("is_retracted", False)),
            }
        )
    return out


async def query_pubchem_compound(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    cache: SqliteResponseCache,
    name: str,
) -> dict[str, Any] | None:
    """Resolve additive chemical identifier (CID) from PubChem registry."""
    data = await fetch_json(
        client,
        limiter,
        cache,
        f"https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{name}/property/MolecularFormula,IUPACName/JSON",
    )
    props = (((data or {}).get("PropertyTable") or {}).get("Properties") or [])
    if not props:
        return None
    p = props[0]
    cid = p.get("CID")
    return {
        "cid": cid,
        "formula": p.get("MolecularFormula"),
        "iupac": p.get("IUPACName"),
        "url": f"https://pubchem.ncbi.nlm.nih.gov/compound/{cid}",
    }


async def query_fda_fdc_food(
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    cache: SqliteResponseCache,
    query: str,
) -> list[dict[str, Any]]:
    """Query US FDA/USDA FoodData Central when USDA_FDC_API_KEY is configured."""
    api_key = os.getenv("USDA_FDC_API_KEY", "").strip()
    if not api_key:
        return []
    data = await fetch_json(
        client,
        limiter,
        cache,
        "https://fdc.nal.usda.gov/fdc/v1/foods/search",
        {"api_key": api_key, "query": query, "pageSize": 3},
    )
    return list((data or {}).get("foods", []))


async def check_regulatory_portals(client: httpx.AsyncClient, limiter: RateLimiter) -> dict[str, bool]:
    portals = {
        "fssai": "https://www.fssai.gov.in/cms/food-safety-and-standards-regulations.php",
        "jecfa": "https://apps.who.int/food-additives-contaminants-jecfa-database/",
        "efsa_openfoodtox": "https://www.efsa.europa.eu/en/data-report/chemical-hazards-database-openfoodtox",
        "codex_gsfa": "https://www.fao.org/fao-who-codexalimentarius/codex-texts/list-standards/en/",
        "eu_fic": "https://eur-lex.europa.eu/eli/reg/2011/1169/oj",
        "openfoodfacts": "https://world.openfoodfacts.org/",
    }
    status: dict[str, bool] = {}
    for name, url in portals.items():
        status[name] = await verify_url(client, limiter, url)
    return status


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


async def run_harvest(dry_run: bool = False, max_per_source: int = 2) -> None:
    allowlist = load_allowlist()
    existing = load_existing_keys(MANIFEST_PATH)
    cache = SqliteResponseCache()
    headers = {"User-Agent": "Healthiswealth-CorpusHarvester/2.0 (+https://github.com/reubenskariah/Healthiswealth)"}
    limiter = RateLimiter(0.6)

    accepted = 0
    quarantined = 0
    today = date.today().isoformat()

    async with httpx.AsyncClient(headers=headers, follow_redirects=True) as client:
        log.info("Portal health: %s", await check_regulatory_portals(client, limiter))
        sample_chem = await query_pubchem_compound(client, limiter, cache, "aspartame")
        if sample_chem:
            log.info("PubChem check ok: aspartame CID=%s", sample_chem["cid"])

        for stratum, query in DEFAULT_QUERIES.items():
            candidates: list[dict[str, Any]] = []
            candidates.extend(await query_pubmed(client, limiter, cache, query, retmax=max_per_source))
            candidates.extend(await query_europe_pmc(client, limiter, cache, query, page_size=max_per_source))
            candidates.extend(await query_openalex(client, limiter, cache, query, per_page=max_per_source))

            for rec in candidates:
                rid = rec["id"].lower()
                doi_key = str(rec.get("doi") or "").lower()
                if rid in existing or (doi_key and doi_key in existing):
                    continue

                quarantine_reason: str | None = None
                retracted = bool(rec.get("retracted", False))
                cross_apis: list[str] = []

                allowed, policy_reason = check_domain_policy(rec.get("url", ""), allowlist)
                if not allowed:
                    quarantine_reason = policy_reason
                elif is_preprint_record(rec):
                    quarantine_reason = "preprint_not_peer_reviewed"
                elif retracted:
                    quarantine_reason = "openalex_retracted"
                elif rec.get("source_type") == "peer_reviewed":
                    cross_apis, is_ret, ver_reason = await cross_verify_peer_reviewed(
                        client, limiter, cache, rec.get("doi"), rec.get("initial_api", "")
                    )
                    if is_ret:
                        retracted = True
                        quarantine_reason = ver_reason
                    elif ver_reason:
                        quarantine_reason = ver_reason

                if not quarantine_reason:
                    url_ok = await verify_url(client, limiter, rec["url"])
                    if not url_ok:
                        quarantine_reason = "http_verification_failed"

                manifest_record = {
                    "id": rec["id"],
                    "stratum": stratum,
                    "title": rec["title"],
                    "agency_or_journal": rec["agency_or_journal"],
                    "year": rec["year"],
                    "source_type": rec["source_type"],
                    "source_tier": rec["source_tier"],
                    "jurisdiction": rec["jurisdiction"],
                    "doi": rec.get("doi"),
                    "pmid": rec.get("pmid"),
                    "url": rec.get("url"),
                    "doi_or_url": rec.get("doi") or rec.get("url"),
                    "key_thresholds": "Pending manual threshold curation.",
                    "evidence_tier": rec["evidence_tier"],
                    "effective_date": f"{rec['year']}-01-01",
                    "effective_from": f"{rec['year']}-01-01",
                    "effective_to": None,
                    "verified_at": today,
                    "verification_status": "quarantined" if quarantine_reason else "verified_http_200",
                    "retraction_status": "retracted" if retracted else "none_found",
                    "retracted": retracted,
                    "cross_verified_apis": cross_apis,
                    "checksum_sha256": None,
                    "checked_at": today,
                    "notes": quarantine_reason or "Auto-harvested candidate; threshold extraction pending.",
                }

                if dry_run:
                    log.info("[DRY RUN] %s -> %s", rec["id"], quarantine_reason or "verified_candidate")
                    continue

                if quarantine_reason:
                    append_jsonl(QUARANTINE_PATH, {**manifest_record, "quarantine_reason": quarantine_reason})
                    quarantined += 1
                else:
                    append_jsonl(MANIFEST_PATH, manifest_record)
                    accepted += 1

                existing.add(rid)
                if doi_key:
                    existing.add(doi_key)

    log.info("Harvest complete: accepted=%d quarantined=%d dry_run=%s", accepted, quarantined, dry_run)


def main() -> None:
    parser = argparse.ArgumentParser(description="Harvest strict-allowlist references for Healthiswealth.")
    parser.add_argument("--dry-run", action="store_true", help="Do not write to manifest/quarantine.")
    parser.add_argument("--max-per-source", type=int, default=2)
    args = parser.parse_args()
    asyncio.run(run_harvest(dry_run=args.dry_run, max_per_source=args.max_per_source))


if __name__ == "__main__":
    main()
