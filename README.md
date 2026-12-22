# Healthiswealth

Personalized food-packet scanner grounded in verified primary food regulations and clinical nutrition guidelines.

Set up your health profile once, scan a barcode or upload a back-of-pack photo, confirm the extracted label preview, and get a deterministic verdict (`OK IN MODERATION`, `CAUTION / LIMIT`, or `AVOID`) with exact reasons, safe portion bounds in grams and servings, and expandable source citations.

> **Non-Diagnostic Decision-Support Notice:** Healthiswealth provides educational, rule-based screening grounded in published food regulations and clinical nutrition guidelines. It does not diagnose disease, prescribe treatment, or replace advice from your doctor, registered dietitian, or allergist. Always verify the physical packet before eating.

## Design rules

- **Deterministic clinical scoring only:** OCR extracts raw text into an editable preview. No LLM makes medical safety decisions or invents mg, ppm, or ADI values.
- **Hard contraindications run before numeric scoring:**
  - IgE allergens (with Indian regional aliases such as `til`/sesame, `rai`/`sarson`/mustard, `moongphali`/peanut, and `atta`/`maida`/`suji`/wheat) plus warnings for FSSAI mandatory allergen blind spots (`sesame`, `mustard`, `celery`, `lupin`, `mollusc`).
  - PKU: hard `AVOID` on aspartame (`INS 951`).
  - G6PD deficiency: hard `AVOID` on fava beans (`Vicia faba`).
  - Celiac disease: hard `AVOID` on gluten or `>20 ppm`, plus 10-50 mg/day exposure tracking.
  - Active bans and revocations: Titanium Dioxide (`E171` / EU 2022/63) and FD&C Red No. 3 (`E127` / US FDA Jan 2025 revocation).
  - CKD + ACEi/ARB/finerenone: hyperkalemia gate on potassium chloride (`INS 508`).
- **Honest handling of missing data:**
  - Missing body weight falls back to ICMR-NIN 2020 adult reference weights (65 kg male, 55 kg female) with a visible note.
  - Declared restrictive nutrients show point plus range values reflecting the FSSAI `-10%` shelf-life floor (`0.90x`) and US FDA Class II conservative upper bound (`1.20x`).
  - Undisclosed additive concentrations use ordered-simplex bounds from descending ingredient order with explicit uncertainty flags.

## Project structure

```text
data/
  manifest.jsonl         # 39-record verified seed corpus
  strata_meta.json       # Target 300 / seed 39 / gap 261 stratum metadata
  rules_db.json          # Versioned deterministic clinical & regulatory rules
  quarantine.jsonl       # Quarantined candidates / retractions
data_pipeline/
  harvest.py             # Async rate-limited multi-source harvester
scripts/
  validate_manifest.py   # Schema, null handling, retraction, and math checks
engine/
  main.py                # FastAPI endpoints
  scorer.py              # Deterministic rules & tolerance engine
  openfoodfacts.py       # Barcode lookup & normalization
  ocr.py                 # Plug-in OCR interface (Tesseract / PaddleOCR / EasyOCR)
tests/
  test_scorer.py         # Unit tests (unittest + pytest compatible)
web/
  src/                   # 3-screen React + Vite + Tailwind CSS UI
```

## Corpus summary

| Stratum | Target | Seed | Gap |
| --- | ---: | ---: | ---: |
| `regulatory_india_global` | 60 | 11 | 49 |
| `additives_toxicology` | 60 | 7 | 53 |
| `clinical_nutrition_conditions` | 65 | 8 | 57 |
| `allergens_intolerances` | 65 | 7 | 58 |
| `label_tolerances_databases` | 50 | 6 | 44 |
| **Total** | **300** | **39** | **261** |

## Local setup

### 1. Backend (FastAPI)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r engine/requirements.txt

# Validate corpus and run tests
python scripts/validate_manifest.py
python -m unittest discover -s tests -v

# Start API server
uvicorn engine.main:app --reload --port 8000
```

API endpoints:
- `GET /health`
- `GET /api/corpus/summary`
- `POST /api/barcode/{code}`
- `POST /api/ocr/extract`
- `POST /api/scan/analyze`

### 2. Frontend (React + Vite)

```bash
cd web
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api` and `/health` to `http://127.0.0.1:8000`.

### 3. Docker Compose

```bash
docker compose up --build
```

Frontend runs at `http://localhost:4173`, API at `http://localhost:8000`.

### 4. Corpus Harvester (optional)

```bash
python data_pipeline/harvest.py --dry-run --max-per-source 2
```

Queries PubMed E-utilities, Europe PMC, Crossref REST API (retraction screening), OpenAlex, JECFA, EFSA OpenFoodTox, and Open Food Facts (India subset). Records with failed DOI/URL verification or retraction notices are written to `data/quarantine.jsonl`.

## License

Code is intended for public educational and research use. External food data from Open Food Facts is subject to the Open Database License (ODbL).
