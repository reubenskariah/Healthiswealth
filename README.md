# Healthiswealth

Personalized food-packet screening application combining deterministic regulatory and clinical rules, Open Food Facts barcode lookup, schema-constrained nutrition-table OCR, and an advisory monotonic machine-learning risk score.

Non-Diagnostic Decision-Support Notice: Healthiswealth provides educational, rule-based screening grounded in published food regulations and clinical nutrition guidelines. It does not diagnose disease, prescribe treatment, or replace advice from a doctor, registered dietitian, or allergist. Always verify the physical packet before eating.

## System Architecture

```text
+-----------------------------------------------------------------------------+
|                                  Input                                      |
|                                                                             |
|  Barcode (camera/manual)               Back-of-Pack Photo (JPEG/PNG/WebP)   |
|  POST/GET /api/barcode/{code}          POST /api/ocr/extract-table          |
|  engine/openfoodfacts.py               engine/ocr_table.py                  |
|  - Open Food Facts API v3              - Gemini Vision REST API (httpx)     |
|  - SQLite cache (7-day TTL)              when GEMINI_API_KEY is set         |
|  - Read rate limiting (0.65 s gap)     - Strict JSON schema, null kept      |
|  - fallback_to_ocr on miss/error       - Local OCR / manual fallback        |
+-------------------+-----------------------------------+---------------------+
                    |                                   |
                    +-----------------+-----------------+
                                      v
+-----------------------------------------------------------------------------+
|                      Normalization & Sanity Validation                      |
|                                                                             |
|  engine/parser.py                      engine/table_validator.py            |
|  - Recursive parenthesis-aware parser  - Per-100 g <= 100 g mass caps       |
|    for nested FSSAI compound items     - Salt-to-sodium derivation (x400)   |
|  - INS/E-code extraction & ranks       - sat_fat + trans_fat <= total_fat   |
|  - Regional Indian alias matching      - added_sugar <= total_sugar         |
|                                        - Atwater macro-to-kcal consistency  |
|                                        - Strict null preservation (no 0s)   |
|                                        - derived / needs_review flags       |
+-------------------------------------+---------------------------------------+
                                      | (User edits & confirms label preview)
                                      v
+-----------------------------------------------------------------------------+
|                         Deterministic Scoring & ML                          |
|                                                                             |
|  1. engine/scorer.py: Hard gates execute FIRST (before any ML score)        |
|     - IgE allergens (Indian aliases + FSSAI blind-spot warnings)            |
|     - PKU (INS 951 aspartame), G6PD (Vicia faba / fava beans)               |
|     - Celiac (>20 ppm threshold and 10-50 mg/day exposure tracking)         |
|     - Active bans/revocations (E171 TiO2 EU 2022/63; E127 FDA Red No. 3)    |
|     - Vanaspati / partially hydrogenated oils (industrial trans fat)        |
|     - CKD + ACEi/ARB/finerenone hyperkalemia warning on INS 508             |
|     - Regulatory tolerance bands (0.90x FSSAI floor to 1.20x FDA upper)     |
|     - ICMR-NIN 2020 fallback weights when omitted (65 kg M / 55 kg F)       |
|  2. engine/featurizer.py                                                    |
|     - Mass-conserving ordered-simplex sampling for unquantified ingredients |
|     - VITAL 4.0 ED05 allergen hazard quotients                              |
|     - 10-feature monotonic risk vector                                      |
|  3. engine/scorer_ml.py (advisory only; never overrides hard gates)         |
|     - Monotonic GBDT trained with 4-fold category GroupKFold splits         |
|     - XGBoost / LightGBM if installed, else scikit-learn HistGradientBoosting|
+-------------------------------------+---------------------------------------+
                                      v
+-----------------------------------------------------------------------------+
|                         Structured Output & UI                              |
|                                                                             |
|  engine/explainer.py                   web/src/components/                  |
|  - Structured rationale objects        - ProfileScreen (localStorage)       |
|    (factor, measured_value,            - ScanScreen (camera, OCR, review)   |
|    user_limit, remaining_budget_pct,   - VerdictScreen (slider, Log Today,  |
|    source_ref, plain explanation)        citations drawer, .txt export)     |
|  - Safe portion (null if blocked)      - BasketScreen (cumulative budget)   |
|  - Linked manifest.jsonl citations     - CompareScreen (2-product table)    |
|                                        - HistoryScreen (offline scans)      |
+-----------------------------------------------------------------------------+
```

## Repository Layout

```text
data/
  manifest.jsonl         # 39-record verified seed corpus
  quarantine.jsonl       # Quarantined/rejected candidates and retractions
  rules_db.json          # Versioned deterministic rules (v1.0.0: 23 additives, 14 allergens)
  sources_audit.json     # Connector registry (domain, tier, rate limit, cache TTL)
  strata_meta.json       # Stratum target/seed/gap metadata (300 / 39 / 261)
  trusted_domains.json   # Explicit domain allowlist and blocked domain substrings

data_pipeline/
  harvest.py             # Async rate-limited harvester with SQLite cache and cross-API checks

scripts/
  validate_manifest.py   # CI validator for allowlist, schema, nulls, retractions, and math

engine/
  main.py                # FastAPI app, CORS, dotenv loading, and HTTP routes
  models.py              # Pydantic v2 request/response schemas
  data_loader.py         # Cached loader for rules_db.json, manifest.jsonl, strata_meta.json
  openfoodfacts.py       # Open Food Facts v3 barcode lookup + SQLite cache
  ocr.py                 # Plug-in local OCR backends (Tesseract/PaddleOCR/EasyOCR/stub)
  ocr_table.py           # Table OCR endpoint logic (Gemini Vision REST + local fallback)
  table_validator.py     # Deterministic nutrient table sanity checks and cell models
  parser.py              # Recursive parenthesis-aware FSSAI compound ingredient parser
  featurizer.py          # Ordered-simplex sampler, VITAL 4.0 ED05 HQ, ML feature vector
  scorer_ml.py           # Monotonic GBDT scorer (XGBoost / LightGBM / sklearn fallback)
  explainer.py           # Citation-linked structured explanation builder
  scorer.py              # Hard gates, tolerance bands, safe portion, basket accumulation
  requirements.txt       # Python backend dependencies

tests/
  fixtures/
    indian_foods.json    # Sample Indian packaged food fixtures
  test_ocr_table.py      # Mocked Gemini Vision, null preservation, and fallback tests
  test_scorer.py         # Allowlist, parser, simplex, validator, gates, ML, and basket tests

web/
  src/
    App.tsx              # Top navigation and localStorage state (profile, basket, history)
    api.ts               # Typed fetch wrappers for FastAPI endpoints
    constants.ts         # Notice text, condition/allergy/med definitions, sample labels
    types.ts             # Shared TypeScript interfaces matching backend schemas
    utils/
      imagePreprocess.ts # Optional client-side grayscale + contrast canvas filter
    components/
      ProfileScreen.tsx
      ScanScreen.tsx
      VerdictScreen.tsx
      BasketScreen.tsx
      CompareScreen.tsx
      HistoryScreen.tsx
      NoticeBanner.tsx
  Dockerfile             # Multi-stage Vite build served by nginx
  nginx.conf             # Reverse proxy for /api/ and /health to the api container

.github/workflows/ci.yml # Runs validate_manifest.py, pytest, and frontend build
Dockerfile               # Backend Python 3.11 container
docker-compose.yml       # Runs api (port 8000) and web (port 4173)
.env.example             # Environment variable template (never commit .env)
```

## Source-Trust & Evidence Pipeline

- **Explicit allowlist (`data/trusted_domains.json`):** Permits only official regulatory bodies (`fssai.gov.in`, `nin.res.in`, `icmr.org.in`, `who.int`, `apps.who.int`, `fao.org`, `monographs.iarc.who.int`, `efsa.europa.eu`, `fda.gov`, `ecfr.gov`, `eur-lex.europa.eu`, `fdc.nal.usda.gov`), peer-reviewed literature/retraction APIs (`eutils.ncbi.nlm.nih.gov`, `pubmed.ncbi.nlm.nih.gov`, `pmc.ncbi.nlm.nih.gov`, `europepmc.org`, `api.crossref.org`, `api.openalex.org`, `doi.org`), and chemical/barcode registries (`pubchem.ncbi.nlm.nih.gov`, `world.openfoodfacts.org`).
- **Automated quarantine (`data/quarantine.jsonl`):** Any unallowlisted host, blocked domain (blogs, news aggregators, ResearchGate mirrors, preprint servers), non-peer-reviewed preprint, failed verification, or retracted paper is routed to `data/quarantine.jsonl` instead of `data/manifest.jsonl`.
- **Cross-API verification and retraction checks:** `data_pipeline/harvest.py` verifies peer-reviewed DOIs across at least 2 APIs (`crossref`, `pubmed`, `openalex`) and inspects Crossref `updated-by` / `update-to`, PubMed publication types, and OpenAlex `is_retracted` flags.
- **CI enforcement:** `scripts/validate_manifest.py` fails if any unallowlisted domain, missing metadata field (`source_tier`, `doi_or_url`, `effective_date`, `effective_from`, `effective_to`, `verified_at`, `verification_status`, `retraction_status`), invalid null placeholder (`""`, `"N/A"`), retracted record, or stratum-math mismatch is present.

### Current manifest status (`data/strata_meta.json` / `data/manifest.jsonl`)

| Stratum | Target | Seed | Gap |
| --- | ---: | ---: | ---: |
| `regulatory_india_global` | 60 | 11 | 49 |
| `additives_toxicology` | 60 | 7 | 53 |
| `clinical_nutrition_conditions` | 65 | 8 | 57 |
| `allergens_intolerances` | 65 | 7 | 58 |
| `label_tolerances_databases` | 50 | 6 | 44 |
| **Total** | **300** | **39** | **261** |

To run the harvester in dry-run mode:

```bash
python data_pipeline/harvest.py --dry-run --max-per-source 2
```

## Local Setup

### Backend (FastAPI)

Create a virtual environment and install dependencies.

Windows (PowerShell):
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r engine/requirements.txt
uvicorn engine.main:app --reload --port 8000
```

macOS / Linux:
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r engine/requirements.txt
uvicorn engine.main:app --reload --port 8000
```

Open `http://127.0.0.1:8000/docs` for the interactive OpenAPI schema or `http://127.0.0.1:8000/health` for a health check. The root path `/` has no route handler and returns HTTP `404` by design.

Model backend note: `engine/requirements.txt` includes `xgboost>=2.1.0`, so Docker and CI runs use `xgboost_monotonic`. If `xgboost` and `lightgbm` are not installed in a local Python environment, `engine/scorer_ml.py` falls back cleanly to scikit-learn's `HistGradientBoostingClassifier` with the same 10-feature monotonic constraints (`sklearn_hist_gbdt_monotonic`).

### Frontend (React + Vite)

```bash
cd web
npm install
npm run dev
```

Open `http://localhost:5173`. In development, `web/vite.config.ts` proxies `/api` and `/health` to `http://127.0.0.1:8000`.

### Environment variables

Copy `.env.example` to `.env` in the repository root and fill in only the values you need:

```bash
cp .env.example .env
```

| Variable | Default | Purpose |
| --- | --- | --- |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173` | Allowed origins for the FastAPI CORS middleware |
| `GEMINI_API_KEY` | empty | Enables Gemini Vision REST OCR in `POST /api/ocr/extract-table` (transcription only) |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model ID used when `GEMINI_API_KEY` is set |
| `OCR_BACKEND` | `auto` | Local OCR fallback selection: `auto`, `tesseract`, `paddleocr`, or `easyocr` |
| `USDA_FDC_API_KEY` | empty | Optional key for the USDA FoodData Central connector in `data_pipeline/harvest.py` |
| `VITE_API_BASE_URL` | `http://localhost:8000` (empty in Vite proxy mode) | Optional explicit API base URL for frontend builds |

Do not commit `.env` or any API keys. `.env` and `.env*.local` are excluded in `.gitignore`.

### Docker Compose

```bash
docker compose up --build
```

- Frontend (nginx): `http://localhost:4173` (proxies `/api/` and `/health` to `api:8000`)
- Backend (FastAPI): `http://localhost:8000`

## API Reference

| Method & Path | Purpose | Key Request / Response Fields |
| --- | --- | --- |
| `GET /health` | Service health check | Response: `status`, `rules_version` |
| `GET /api/corpus/summary` | Corpus coverage summary | Response: `active_records`, `strata_meta` |
| `GET /api/model/info` | Active ML scorer diagnostics | Response: `backend`, `group_cv_auc`, `n_samples`, `categories`, `note` |
| `POST /api/barcode/{code}` | Lookup barcode in Open Food Facts v3 (SQLite-cached) | Response: `found`, `barcode`, `label`, `data_source`, `cache_hit`, `fallback_to_ocr`, `message` |
| `GET /api/barcode/{code}` | Same as `POST /api/barcode/{code}` | Same as above |
| `POST /api/ocr/extract` | Basic local OCR text extraction | Multipart `file` (`image/*`, <=10 MB); response: `backend_used`, `raw_text`, `label`, `warnings` |
| `POST /api/ocr/extract-table` | Structured nutrition-table OCR + sanity validation | Multipart `file` (`image/*`, <=10 MB); response: `extraction_source`, `backend_used`, `table_detected`, `bbox`, `serving_size_g`, `columns_present`, `nutrients[]`, `ingredients_text`, `allergen_statement`, `legibility_notes`, `validation`, `raw_text` |
| `POST /api/scan/analyze` | Single-packet deterministic gates + advisory ML analysis | Request: `profile`, `label`; response: `verdict`, `headline`, `summary_reasons`, `hard_gates`, `nutrient_flags`, `additive_flags`, `allergen_hazard_quotients`, `explanations`, `safe_portion`, `ml_risk_score`, `ml_risk_band`, `ml_model_backend`, `evidence`, `non_diagnostic_notice` |
| `POST /api/basket/analyze` | Cumulative daily budget across multiple packets + swap hints | Request: `profile`, `items[]` (`label`, `grams`); response: `overall_verdict`, `item_count`, `hard_gates`, `nutrient_totals[]`, `swap_suggestions[]`, `non_diagnostic_notice` |

## Verification & Testing

```bash
# Validate allowlist, schema, nulls, retraction status, and stratum math
python scripts/validate_manifest.py

# Optional: also probe live HTTP 200 status for manifest URLs
python scripts/validate_manifest.py --check-http

# Run backend unit tests (unittest; pytest also passes in CI)
python -m unittest discover -s tests -v

# Type-check and build the frontend
cd web && npm run build
```

Current test coverage includes `tests/test_scorer.py` (12 tests) and `tests/test_ocr_table.py` (3 tests) covering allowlist rejection, recursive compound ingredient parsing, ordered-simplex mass conservation, table validation and salt-to-sodium derivation, `null` preservation, mocked Gemini Vision OCR and fallbacks, PKU/G6PD/celiac/CKD+INS 508/vanaspati gates, Indian allergen blind spots, monotonic ML constraints, missing-weight fallbacks, and basket accumulation.

## Current Limitations & Known Constraints

- **Corpus coverage is partial:** `data/manifest.jsonl` holds 39 verified seed records against a 300-record target (261 remaining across the 5 strata). `data/rules_db.json` currently covers 23 INS/E additives and 14 allergen groups; unlisted additives and vague label phrases (such as generic `"spices and condiments"`) are not inferred.
- **Gemini Vision API availability:** Calling Gemini Vision depends on network access, valid quota, and service availability. Free-tier traffic can hit intermittent `503` or rate-limit responses; the extractor currently makes a single request with a 35 s timeout and falls back to local OCR / manual review rather than retrying in a loop.
- **Local OCR dependency:** Offline photo extraction requires an installed OCR runtime (`tesseract`, `paddleocr`, or `easyocr`). When none is present or text is unreadable, `engine/ocr_table.py` returns `manual_fallback` for manual entry.
- **Strict `null` preservation:** Unprinted or illegible nutrition cells are left as `null` rather than imputed as `0`. Packets missing declared nutrients receive `status: "missing"` flags and require checking the physical label.
- **Advisory ML dataset:** `engine/scorer_ml.py` trains on a synthetic category-grouped corpus (8 categories, 120 samples per category) to guarantee monotonic scoring behavior across unseen food categories. It is advisory only and never replaces clinical guidelines or hard gates.
- **Local-only user state:** Profiles, daily baskets, and scan history are stored in browser `localStorage` with no user accounts or server-side persistence.
- **Advisory scope only:** Output is decision-support screening, not a medical diagnosis, prescription, or allergy clearance.

## License

Code is provided for educational and research use. External product data fetched from Open Food Facts is subject to the Open Database License (ODbL).
