"""FastAPI entrypoint for the Healthiswealth food-packet scanner."""

from __future__ import annotations

import os

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()

from engine.data_loader import load_manifest_index, load_rules_db, load_strata_meta
from engine.models import (
    AnalysisResponse,
    AnalyzeRequest,
    BarcodeLookupResponse,
    BasketAnalyzeRequest,
    BasketAnalyzeResponse,
    OcrExtractResponse,
)
from engine.ocr import extract_label_from_image
from engine.ocr_table import TableExtractResponse, extract_table_from_image
from engine.openfoodfacts import lookup_barcode
from engine.scorer import analyze_basket, analyze_product
from engine.scorer_ml import get_trained_scorer

app = FastAPI(
    title="Healthiswealth API",
    version="2.0.0",
    description="Deterministic clinical gates + monotonic ML scoring engine with citation traceability.",
)

allowed_origins = os.getenv(
    "CORS_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173",
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in allowed_origins if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    rules = load_rules_db()
    return {"status": "ok", "rules_version": rules["schema_version"]}


@app.get("/api/corpus/summary")
def corpus_summary() -> dict:
    meta = load_strata_meta()
    manifest = load_manifest_index()
    return {"active_records": len(manifest), "strata_meta": meta}


@app.get("/api/model/info")
def model_info() -> dict:
    scorer = get_trained_scorer()
    return {
        "backend": scorer.backend,
        "group_cv_auc": scorer.group_cv_auc,
        "n_samples": scorer.n_samples,
        "categories": list(scorer.categories),
        "note": "Advisory monotonic GBDT executed strictly after deterministic hard gates.",
    }


@app.post("/api/barcode/{code}", response_model=BarcodeLookupResponse)
async def barcode_lookup_post(code: str) -> BarcodeLookupResponse:
    return await lookup_barcode(code)


@app.get("/api/barcode/{code}", response_model=BarcodeLookupResponse)
async def barcode_lookup_get(code: str) -> BarcodeLookupResponse:
    return await lookup_barcode(code)


@app.post("/api/ocr/extract", response_model=OcrExtractResponse)
async def ocr_extract(file: UploadFile = File(...)) -> OcrExtractResponse:
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Please upload an image file (JPEG, PNG, or WebP).")
    image_bytes = await file.read()
    if len(image_bytes) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Image exceeds 10 MB limit.")
    return extract_label_from_image(image_bytes)


@app.post("/api/ocr/extract-table", response_model=TableExtractResponse)
async def ocr_extract_table(file: UploadFile = File(...)) -> TableExtractResponse:
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Please upload an image file (JPEG, PNG, or WebP).")
    image_bytes = await file.read()
    if len(image_bytes) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Image exceeds 10 MB limit.")
    return extract_table_from_image(image_bytes, mime_type=file.content_type)


@app.post("/api/scan/analyze", response_model=AnalysisResponse)
def scan_analyze(req: AnalyzeRequest) -> AnalysisResponse:
    return analyze_product(req.profile, req.label)


@app.post("/api/basket/analyze", response_model=BasketAnalyzeResponse)
def basket_analyze(req: BasketAnalyzeRequest) -> BasketAnalyzeResponse:
    return analyze_basket(req.profile, req.items)
