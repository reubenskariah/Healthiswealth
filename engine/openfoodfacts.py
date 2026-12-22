"""Async Open Food Facts barcode lookup and field normalization."""

from __future__ import annotations

import re
from typing import Any, Optional

import httpx

from engine.models import BarcodeLookupResponse, ConfirmedLabel, NutritionPer100g

OFF_API_BASE = "https://world.openfoodfacts.org/api/v2/product"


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
            message="Invalid barcode format. Enter digits only.",
        )

    headers = {"User-Agent": "Healthiswealth/1.0 (+https://github.com/reubenskariah/Healthiswealth)"}
    url = f"{OFF_API_BASE}/{clean_code}.json"
    try:
        async with httpx.AsyncClient(headers=headers, timeout=12.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            payload = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        return BarcodeLookupResponse(
            found=False,
            barcode=clean_code,
            message=f"Could not reach Open Food Facts ({exc}). Use photo/manual entry instead.",
        )

    if payload.get("status") != 1 or not payload.get("product"):
        return BarcodeLookupResponse(
            found=False,
            barcode=clean_code,
            message="Product not found in Open Food Facts. Take a back-of-pack photo or enter label values.",
        )

    label = map_off_product(clean_code, payload["product"])
    return BarcodeLookupResponse(
        found=True,
        barcode=clean_code,
        label=label,
        message="Product loaded from Open Food Facts. Confirm values against your physical packet before checking.",
    )
