"""Open Food Facts API v3 barcode lookup with SQLite caching and read rate limiting.

Automatically signals fallback_to_ocr=True on misses or network errors so the
frontend transitions smoothly to back-of-pack photo OCR.
"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Optional

import httpx

from engine.models import BarcodeLookupResponse, ConfirmedLabel, NutritionPer100g

OFF_API_V3_BASE = "https://world.openfoodfacts.org/api/v3/product"
OFF_CACHE_DB = Path(__file__).resolve().parent.parent / "data" / "cache" / "off_cache.sqlite"
CACHE_TTL_SECONDS = 86400 * 7
MIN_READ_INTERVAL_SECONDS = 0.65  # Respect Open Food Facts read rate limits (~90 req/min max)

_last_request_ts = 0.0
_rate_lock = asyncio.Lock()


def _init_cache(db_path: Path = OFF_CACHE_DB) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS off_products (
                barcode TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                fetched_at REAL NOT NULL
            )
            """
        )


def _cache_get(barcode: str, db_path: Path = OFF_CACHE_DB) -> Optional[dict[str, Any]]:
    _init_cache(db_path)
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT payload_json, fetched_at FROM off_products WHERE barcode = ?",
            (barcode,),
        ).fetchone()
    if not row:
        return None
    payload_json, fetched_at = row
    if time.time() - fetched_at > CACHE_TTL_SECONDS:
        return None
    try:
        return json.loads(payload_json)
    except ValueError:
        return None


def _cache_set(barcode: str, payload: dict[str, Any], db_path: Path = OFF_CACHE_DB) -> None:
    _init_cache(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO off_products (barcode, payload_json, fetched_at) VALUES (?, ?, ?)",
            (barcode, json.dumps(payload), time.time()),
        )


def _to_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        num = float(val)
        return num if num >= 0 else None
    except (TypeError, ValueError):
        return None


def _parse_serving_grams(serving_size: Optional[str]) -> float:
    if not serving_size:
        return 30.0
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:g|ml)\b", str(serving_size), flags=re.IGNORECASE)
    if match:
        val = float(match.group(1))
        if val > 0:
            return val
    return 30.0


def map_off_product(barcode: str, product: dict[str, Any]) -> ConfirmedLabel:
    nutriments = product.get("nutriments") or {}

    sodium_g = _to_float(nutriments.get("sodium_100g"))
    sodium_mg = round(sodium_g * 1000.0, 1) if sodium_g is not None else None
    if sodium_mg is None:
        salt_g = _to_float(nutriments.get("salt_100g"))
        if salt_g is not None:
            sodium_mg = round(salt_g * 400.0, 1)

    potassium_g = _to_float(nutriments.get("potassium_100g"))
    potassium_mg = round(potassium_g * 1000.0, 1) if potassium_g is not None else None

    phosphorus_g = _to_float(nutriments.get("phosphorus_100g"))
    phosphorus_mg = round(phosphorus_g * 1000.0, 1) if phosphorus_g is not None else None

    nutrition = NutritionPer100g(
        energy_kcal=_to_float(nutriments.get("energy-kcal_100g")),
        sodium_mg=sodium_mg,
        added_sugar_g=_to_float(nutriments.get("added-sugars_100g")),
        total_sugar_g=_to_float(nutriments.get("sugars_100g")),
        saturated_fat_g=_to_float(nutriments.get("saturated-fat_100g")),
        trans_fat_g=_to_float(nutriments.get("trans-fat_100g")),
        potassium_mg=potassium_mg,
        phosphorus_mg=phosphorus_mg,
        protein_g=_to_float(nutriments.get("proteins_100g")),
        fiber_g=_to_float(nutriments.get("fiber_100g")),
    )

    allergens_raw = product.get("allergens_from_ingredients") or product.get("allergens") or ""
    allergen_text = str(allergens_raw).replace("en:", "").replace(",", ", ").strip()

    ingredients_text = (
        product.get("ingredients_text_en")
        or product.get("ingredients_text")
        or ""
    ).strip()

    return ConfirmedLabel(
        product_name=product.get("product_name") or f"Product {barcode}",
        brand=product.get("brands") or None,
        barcode=barcode,
        serving_size_g=_parse_serving_grams(product.get("serving_size")),
        ingredients_text=ingredients_text,
        allergen_declaration_text=allergen_text,
        nutrition_per_100g=nutrition,
        source="barcode",
    )


async def lookup_barcode(barcode: str) -> BarcodeLookupResponse:
    clean_code = re.sub(r"\D+", "", barcode)
    if not clean_code:
        return BarcodeLookupResponse(
            found=False,
            barcode=barcode,
            message="Invalid barcode format. Enter digits only or upload a back-of-pack photo.",
            fallback_to_ocr=True,
        )

    cached = _cache_get(clean_code)
    if cached and cached.get("product"):
        label = map_off_product(clean_code, cached["product"])
        return BarcodeLookupResponse(
            found=True,
            barcode=clean_code,
            label=label,
            message="Loaded from local Open Food Facts v3 cache. Confirm values against your packet.",
            data_source="Open Food Facts v3 (cached)",
            cache_hit=True,
            fallback_to_ocr=False,
        )

    global _last_request_ts
    async with _rate_lock:
        elapsed = time.monotonic() - _last_request_ts
        if elapsed < MIN_READ_INTERVAL_SECONDS:
            await asyncio.sleep(MIN_READ_INTERVAL_SECONDS - elapsed)
        _last_request_ts = time.monotonic()

    headers = {"User-Agent": "Healthiswealth/2.0 (personalized-scanner; +https://github.com/reubenskariah/Healthiswealth)"}
    url = f"{OFF_API_V3_BASE}/{clean_code}.json"
    try:
        async with httpx.AsyncClient(headers=headers, timeout=12.0) as client:
            resp = await client.get(url)
            if resp.status_code == 404:
                return BarcodeLookupResponse(
                    found=False,
                    barcode=clean_code,
                    message="Barcode not found in Open Food Facts v3. Switching to back-of-pack photo OCR.",
                    data_source="Open Food Facts v3",
                    fallback_to_ocr=True,
                )
            resp.raise_for_status()
            payload = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        return BarcodeLookupResponse(
            found=False,
            barcode=clean_code,
            message=f"Open Food Facts v3 unreachable ({exc}). Use back-of-pack photo OCR instead.",
            data_source="Open Food Facts v3",
            fallback_to_ocr=True,
        )

    status = payload.get("status")
    product = payload.get("product")
    if status not in {"success", "success_with_warnings", 1} or not product:
        return BarcodeLookupResponse(
            found=False,
            barcode=clean_code,
            message="Product not found in Open Food Facts v3. Use back-of-pack photo OCR instead.",
            data_source="Open Food Facts v3",
            fallback_to_ocr=True,
        )

    _cache_set(clean_code, {"product": product})
    label = map_off_product(clean_code, product)
    return BarcodeLookupResponse(
        found=True,
        barcode=clean_code,
        label=label,
        message="Loaded from Open Food Facts v3. Confirm values against your physical packet before checking.",
        data_source="Open Food Facts v3",
        cache_hit=False,
        fallback_to_ocr=False,
    )
