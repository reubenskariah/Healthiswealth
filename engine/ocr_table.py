"""Nutrition table detector and structured extractor (`POST /api/ocr/extract-table`).

Strict rule: Vision/OCR extracts text and table geometry only. It never performs
clinical safety decisions or fills unprinted nutrition cells with 0.
"""

from __future__ import annotations

import io
import re
from typing import Optional

from pydantic import BaseModel, Field

from engine.ocr import get_ocr_backend
from engine.table_validator import ExtractedNutrientCell, TableValidationResult, validate_nutrition_cells


class BoundingBox(BaseModel):
    x: int
    y: int
    width: int
    height: int


class TableExtractResponse(BaseModel):
    backend_used: str
    table_detected: bool
    bbox: Optional[BoundingBox] = None
    serving_size_g: Optional[float] = None
    columns_present: list[str] = Field(default_factory=list)
    nutrients: list[ExtractedNutrientCell] = Field(default_factory=list)
    ingredients_text: str = ""
    allergen_statement: str = ""
    legibility_notes: list[str] = Field(default_factory=list)
    validation: TableValidationResult
    raw_text: str = ""


NUTRIENT_SPECS: list[tuple[str, str, str, str]] = [
    ("energy_kcal", "Energy", "kcal", r"(?:energy|calories?)\b"),
    ("protein_g", "Protein", "g", r"\bprotein\b"),
    ("carbs_g", "Carbohydrate", "g", r"\b(?:total\s*)?carbohydrate?s?\b"),
    ("total_sugar_g", "Total Sugars", "g", r"\btotal\s*sugars?\b|\bsugars?\b"),
    ("added_sugar_g", "Added Sugars", "g", r"\badded\s*sugars?\b"),
    ("total_fat_g", "Total Fat", "g", r"\btotal\s*fat\b"),
    ("saturated_fat_g", "Saturated Fat", "g", r"\bsaturated\s*fat(?:ty\s*acids)?\b|\bsat\.?\s*fat\b"),
    ("trans_fat_g", "Trans Fat", "g", r"\btrans\s*fat(?:ty\s*acids)?\b"),
    ("fiber_g", "Dietary Fiber", "g", r"\b(?:dietary\s*)?fib(?:er|re)\b"),
    ("sodium_mg", "Sodium", "mg", r"\bsodium\b"),
    ("salt_g", "Salt", "g", r"\bsalt\b"),
    ("potassium_mg", "Potassium", "mg", r"\bpotassium\b"),
    ("phosphorus_mg", "Phosphorus", "mg", r"\bphosphorus\b"),
]


def _detect_table_bbox(image_bytes: bytes) -> tuple[bool, Optional[BoundingBox], list[str]]:
    """Detect approximate nutrition table rectangle and legibility notes via OpenCV."""
    notes: list[str] = []
    try:
        import cv2
        import numpy as np
        from PIL import Image

        arr = np.array(Image.open(io.BytesIO(image_bytes)).convert("RGB"))
        h, w = arr.shape[:2]
        gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)

        # Legibility check: Laplacian variance blur score + brightness
        blur_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        mean_lum = float(gray.mean())
        if blur_var < 60.0:
            notes.append("Image appears slightly blurry; double-check digits in the editable table.")
        if mean_lum < 75.0:
            notes.append("Low lighting detected; retaking under brighter light may improve OCR.")
        elif mean_lum > 225.0:
            notes.append("High glare detected on packet; angle the camera slightly to reduce reflections.")

        # Detect rectangular bordered table region
        edges = cv2.Canny(gray, 50, 150)
        contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        best_area = 0
        best_box: Optional[BoundingBox] = None
        min_area = 0.08 * w * h
        for cnt in contours:
            x, y, bw, bh = cv2.boundingRect(cnt)
            area = bw * bh
            if area >= min_area and area > best_area and 0.35 <= bw / max(bh, 1) <= 3.5:
                best_area = area
                best_box = BoundingBox(x=int(x), y=int(y), width=int(bw), height=int(bh))

        if best_box is not None:
            return True, best_box, notes
        return False, None, notes
    except Exception:  # noqa: BLE001
        notes.append("Image geometry check skipped; review extracted table cells manually.")
        return False, None, notes


def _detect_columns(raw_text: str) -> list[str]:
    lower = raw_text.lower()
    cols: list[str] = []
    if re.search(r"per\s*100\s*(?:g|ml)", lower):
        cols.append("per_100g")
    if re.search(r"per\s*serv(?:e|ing)", lower):
        cols.append("per_serving")
    if re.search(r"%\s*rda|%\s*dv|daily\s*value", lower):
        cols.append("pct_rda")
    return cols


def _extract_row_numbers(line: str) -> list[float]:
    nums: list[float] = []
    for m in re.finditer(r"(\d+(?:[.,]\d+)?)", line):
        try:
            nums.append(float(m.group(1).replace(",", ".")))
        except ValueError:
            continue
    return nums


def parse_structured_table(
    raw_text: str,
    *,
    table_detected: bool = False,
    bbox: Optional[BoundingBox] = None,
    legibility_notes: Optional[list[str]] = None,
    backend_used: str = "parser",
) -> TableExtractResponse:
    """Parse OCR text into structured per-100g/per-serving nutrient cells + validation."""
    notes = list(legibility_notes or [])
    columns = _detect_columns(raw_text)
    lines = [ln.strip() for ln in (raw_text or "").splitlines() if ln.strip()]

    # Serving size (supports g or ml)
    serving_g: Optional[float] = None
    sm = re.search(r"serving\s*size\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*(?:g|ml)\b", raw_text, flags=re.IGNORECASE)
    if sm:
        serving_g = float(sm.group(1).replace(",", "."))

    # Ingredients and allergen statement
    ing_match = re.search(
        r"ingredients?\s*[:\-]?\s*(.+?)(?:\n\s*(?:nutrition|allergen|contains|storage|manufactured|best before|net weight)|$)",
        raw_text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    ingredients_text = ing_match.group(1).replace("\n", " ").strip() if ing_match else ""

    all_match = re.search(
        r"(?:allergen(?:s| advice| information)?|contains)\s*[:\-]\s*(.+?)(?:\n|$)",
        raw_text,
        flags=re.IGNORECASE,
    )
    allergen_statement = all_match.group(1).strip() if all_match else ""

    extracted_100: dict[str, Optional[float]] = {key: None for key, _, _, _ in NUTRIENT_SPECS}
    extracted_srv: dict[str, Optional[float]] = {key: None for key, _, _, _ in NUTRIENT_SPECS}

    has_100 = "per_100g" in columns
    has_srv = "per_serving" in columns
    if not has_100 and has_srv:
        notes.append("Only 'per serving' column detected; verify conversion to per 100 g.")

    for line in lines:
        for key, _label, _unit, pattern in NUTRIENT_SPECS:
            if extracted_100[key] is not None or extracted_srv[key] is not None:
                continue
            if re.search(pattern, line, flags=re.IGNORECASE):
                # Avoid matching "added sugar" as "total sugar"
                if key == "total_sugar_g" and re.search(r"added\s*sugar", line, flags=re.IGNORECASE):
                    continue
                nums = _extract_row_numbers(line)
                if not nums:
                    continue
                if has_100 and has_srv and len(nums) >= 2:
                    if columns.index("per_100g") < columns.index("per_serving"):
                        extracted_100[key] = nums[0]
                        extracted_srv[key] = nums[1]
                    else:
                        extracted_srv[key] = nums[0]
                        extracted_100[key] = nums[1]
                elif not has_100 and has_srv:
                    extracted_srv[key] = nums[0]
                    if serving_g and serving_g > 0:
                        extracted_100[key] = round(nums[0] * (100.0 / serving_g), 2)
                else:
                    extracted_100[key] = nums[0]

    # Run deterministic sanity validator
    validation, validated_vals = validate_nutrition_cells(
        energy_kcal=extracted_100["energy_kcal"],
        protein_g=extracted_100["protein_g"],
        carbs_g=extracted_100["carbs_g"],
        total_sugar_g=extracted_100["total_sugar_g"],
        added_sugar_g=extracted_100["added_sugar_g"],
        total_fat_g=extracted_100["total_fat_g"],
        saturated_fat_g=extracted_100["saturated_fat_g"],
        trans_fat_g=extracted_100["trans_fat_g"],
        fiber_g=extracted_100["fiber_g"],
        sodium_mg=extracted_100["sodium_mg"],
        salt_g=extracted_100["salt_g"],
        potassium_mg=extracted_100["potassium_mg"],
        phosphorus_mg=extracted_100["phosphorus_mg"],
    )

    issue_map: dict[str, list[str]] = {}
    for iss in validation.issues:
        if iss.severity in {"error", "needs_review"}:
            issue_map.setdefault(iss.field, []).append(iss.message)

    cells: list[ExtractedNutrientCell] = []
    for key, label, unit, _pat in NUTRIENT_SPECS:
        val100 = validated_vals.get(key)
        is_derived = key in validation.derived_fields or (
            not has_100 and has_srv and val100 is not None and serving_g is not None
        )
        reasons = issue_map.get(key, [])
        cells.append(
            ExtractedNutrientCell(
                key=key,
                label=label,
                value_per_100g=val100,
                value_per_serving=extracted_srv.get(key),
                unit=unit,
                derived=is_derived,
                needs_review=bool(reasons),
                review_reason=" ".join(reasons) if reasons else None,
            )
        )

    detected = table_detected or (len([c for c in cells if c.value_per_100g is not None]) >= 3)
    return TableExtractResponse(
        backend_used=backend_used,
        table_detected=detected,
        bbox=bbox,
        serving_size_g=serving_g,
        columns_present=columns or ["per_100g_assumed"],
        nutrients=cells,
        ingredients_text=ingredients_text,
        allergen_statement=allergen_statement,
        legibility_notes=notes,
        validation=validation,
        raw_text=raw_text,
    )


def extract_table_from_image(image_bytes: bytes) -> TableExtractResponse:
    table_detected, bbox, notes = _detect_table_bbox(image_bytes)
    backend, backend_warnings = get_ocr_backend()
    notes.extend(backend_warnings)

    raw_text = ""
    if image_bytes:
        try:
            raw_text = backend.extract_text(image_bytes)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"OCR backend '{backend.name}' failed: {exc}. Edit the table manually.")

    if not raw_text.strip():
        notes.append("No text extracted from image. Retake in bright lighting or fill the table manually.")

    return parse_structured_table(
        raw_text,
        table_detected=table_detected,
        bbox=bbox,
        legibility_notes=notes,
        backend_used=backend.name,
    )
