# Healthiswealth

Personalized food-packet scanner built on a strict allowlist of official food regulations, clinical guidelines, and peer-reviewed toxicology sources.

Set up your health profile once, scan a barcode (Open Food Facts v3 with local SQLite cache) or upload a back-of-pack photo (client-side grayscale/contrast preprocessing + table OCR with amber `needs_review` highlights), confirm the label, and get a verdict (`OK IN MODERATION`, `CAUTION / LIMIT`, or `AVOID`) with reasons, safe portion limits, daily basket accumulation, side-by-side comparison, offline scan history, and expandable source citations.

> **Non-Diagnostic Decision-Support Notice:** Healthiswealth provides educational, rule-based screening grounded in published food regulations and clinical nutrition guidelines. It does not diagnose disease, prescribe treatment, or replace advice from your doctor, registered dietitian, or allergist. Always verify the physical packet before eating.

## Key principles

- **Strict source-trust policy (`data/trusted_domains.json`):** Only allowlisted official regulatory agencies, peer-reviewed APIs (`>=2` cross-API verification across Crossref, PubMed, OpenAlex), and chemical/barcode registries enter `data/manifest.jsonl`. Blogs, news aggregators, ResearchGate mirrors, preprints, and retracted papers are quarantined to `data/quarantine.jsonl`.
- **No LLM safety judgments:** Vision/OCR extracts text and table geometry only. Hard clinical/regulatory gates run deterministically BEFORE the advisory monotonic gradient-boosted model (`xgboost` when installed, `lightgbm`, or built-in scikit-learn `HistGradientBoostingClassifier` with monotonic constraints).
- **Hard gates run first:**
  - IgE allergens (including Indian aliases: `maida`/`atta`/`suji`, `til`/`ellu`, `rai`/`sarson`, `moongphali`) plus FSSAI blind-spot warnings for sesame, mustard, celery, lupin, and molluscs.
  - PKU (`INS 951` aspartame), G6PD deficiency (`Vicia faba` / fava beans), celiac (`>20 ppm` / `10-50 mg/day` exposure tracking).
  - Active bans/revocations (`E171` titanium dioxide EU 2022/63; `E127` FD&C Red No. 3 US FDA Jan 2025).
  - `vanaspati` / partially hydrogenated oils (industrial trans fat risk).
  - CKD + ACEi/ARB/finerenone hyperkalemia gate on `INS 508` potassium salts.
- **Honest uncertainty:** Missing body weight falls back to ICMR-NIN 2020 reference weights (65 kg male, 55 kg female). Unprinted nutrition cells remain `null` (never `0`). Nutrient ranges reflect FSSAI `-10%` shelf-life floor (`0.90x`) to US FDA Class II upper bound (`1.20x`). Undisclosed additive amounts use mass-conserving ordered-simplex sampling.

## Corpus summary

| Stratum | Target | Seed | Gap |
| --- | ---: | ---: | ---: |
| `regulatory_india_global` | 60 | 11 | 49 |
| `additives_toxicology` | 60 | 7 | 53 |
| `clinical_nutrition_conditions` | 65 | 8 | 57 |
| `allergens_intolerances` | 65 | 7 | 58 |
| `label_tolerances_databases` | 50 | 6 | 44 |
| **Total** | **300** | **39** | **261** |

## API endpoints

- `GET /health`
- `GET /api/corpus/summary`
- `GET /api/model/info`
- `POST /api/barcode/{code}` (Open Food Facts v3 + SQLite cache + OCR fallback flag)
- `POST /api/ocr/extract` (text OCR preview)
- `POST /api/ocr/extract-table` (structured table cells, bbox, legibility notes, sanity validation)
- `POST /api/scan/analyze` (hard gates, tolerance bands, simplex bounds, VITAL 4.0 HQ, monotonic ML score, citations)
- `POST /api/basket/analyze` (cumulative daily budget across multiple packets + swap suggestions)

## Local run (PowerShell)

**Terminal 1: Backend**
```powershell
cd D:\projects\Healthiswealth
uvicorn engine.main:app --reload --port 8000
```

**Terminal 2: Frontend**
```powershell
cd D:\projects\Healthiswealth\web
npm run dev
```
Open `http://localhost:5173`.

## Tests & corpus validation

```powershell
python scripts/validate_manifest.py
python -m unittest discover -s tests -v
cd web; npm run build
```

Docker Compose:
```powershell
docker compose up --build
```
Frontend runs at `http://localhost:4173`, API at `http://localhost:8000`.
