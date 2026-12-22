"""Nutrition table detector and structured extractor (`POST /api/ocr/extract-table`).

Strict rule: Vision/OCR extracts text and table geometry only. It never performs
clinical safety decisions, invents values, or fills unprinted nutrition cells with 0.

When `GEMINI_API_KEY` is configured, uses the Gemini Vision REST API with strict
JSON schema output (`responseMimeType="application/json"`). When unset or when the
API call fails, gracefully falls back to local OCR (Tesseract/PaddleOCR/EasyOCR)
or manual entry.
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
from typing import Any, Optional

import httpx
from pydantic import BaseModel, Field

from engine.ocr import get_ocr_backend
from engine.table_validator import ExtractedNutrientCell, TableValidationResult, validate_nutrition_cells

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"


class BoundingBox(BaseModel):
    x: int
    y: int
    width: int
    height: int


class TableExtractResponse(BaseModel):
    backend_used: str
    extraction_source: str = "manual_fallback"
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

VALID_NUTRIENT_KEYS = {k for k, _, _, _ in NUTRIENT_SPECS}

GEMINI_PROMPT = (
    "You are a strict food-packet OCR transcription engine for Indian and global packaged foods. "
    "Transcribe ONLY text and numbers visibly printed on the uploaded image. "
    "Rules:\n"
    "1. Use null for any nutrient, serving size, or cell that is NOT printed or is illegible. NEVER substitute 0 or guess.\n"
    "2. Preserve exact row-column alignment across per_100g, per_serving, and pct_rda columns.\n"
    "3. Return sodium_mg in mg and salt_g in g exactly as printed (do not convert or invent missing values).\n"
    "4. Lower confidence (0.0 to 1.0) on blurry, skewed, foil-glare, or partially hidden cells.\n"
    "5. Transcribe ingredients_text verbatim preserving nested parentheses/brackets and INS/E codes.\n"
    "6. Transcribe allergen_statement verbatim if printed, else empty string.\n"
    "7. Do NOT perform any health, nutrition, or safety judgment. Output JSON only."
)

GEMINI_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "table_detected": {"type": "BOOLEAN"},
        "serving_size_g": {"type": "NUMBER", "nullable": True},
        "columns_present": {
            "type": "ARRAY",
            "items": {"type": "STRING"},
        },
        "nutrients": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "key": {"type": "STRING"},
                    "value_per_100g": {"type": "NUMBER", "nullable": True},
                    "value_per_serving": {"type": "NUMBER", "nullable": True},
                    "unit": {"type": "STRING"},
                    "confidence": {"type": "NUMBER", "nullable": True},
                },
                "required": ["key", "value_per_100g", "value_per_serving", "unit", "confidence"],
            },
        },
        "ingredients_text": {"type": "STRING"},
        "allergen_statement": {"type": "STRING"},
        "legibility_notes": {
            "type": "ARRAY",
            "items": {"type": "STRING"},
        },
    },
    "required": [
        "table_detected",
        "serving_size_g",
        "columns_present",
        "nutrients",
        "ingredients_text",
        "allergen_statement",
        "legibility_notes",
    ],
}


def _to_optional_float(value: Any) -> Optional[float]:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _build_cells_and_validate(
    *,
    raw_100: dict[str, Optional[float]],
    raw_srv: dict[str, Optional[float]],
    confidences: dict[str, Optional[float]],
    serving_g: Optional[float],
    columns: list[str],
) -> tuple[list[ExtractedNutrientCell], TableValidationResult]:
    """Convert per-serving -> per-100g only when needed (marking derived=True) and validate."""
    has_100 = "per_100g" in columns
    has_srv = "per_serving" in columns
    derived_from_serving: set[str] = set()

    working_100 = dict(raw_100)
    if serving_g and serving_g > 0:
        for key, _label, _unit, _pat in NUTRIENT_SPECS:
            if working_100.get(key) is None and raw_srv.get(key) is not None and (has_srv or not has_100):
                working_100[key] = round((raw_srv[key] or 0.0) * (100.0 / serving_g), 2)
                derived_from_serving.add(key)

    validation, validated_vals = validate_nutrition_cells(
        energy_kcal=working_100.get("energy_kcal"),
        protein_g=working_100.get("protein_g"),
        carbs_g=working_100.get("carbs_g"),
        total_sugar_g=working_100.get("total_sugar_g"),
        added_sugar_g=working_100.get("added_sugar_g"),
        total_fat_g=working_100.get("total_fat_g"),
        saturated_fat_g=working_100.get("saturated_fat_g"),
        trans_fat_g=working_100.get("trans_fat_g"),
        fiber_g=working_100.get("fiber_g"),
        sodium_mg=working_100.get("sodium_mg"),
        salt_g=working_100.get("salt_g"),
        potassium_mg=working_100.get("potassium_mg"),
        phosphorus_mg=working_100.get("phosphorus_mg"),
    )

    issue_map: dict[str, list[str]] = {}
    for iss in validation.issues:
        if iss.severity in {"error", "needs_review"}:
            issue_map.setdefault(iss.field, []).append(iss.message)

    cells: list[ExtractedNutrientCell] = []
    for key, label, unit, _pat in NUTRIENT_SPECS:
        val100 = validated_vals.get(key)
        is_derived = (key in validation.derived_fields) or (key in derived_from_serving)
        conf = confidences.get(key)
        reasons = list(issue_map.get(key, []))
        if conf is not None and conf < 0.65 and val100 is not None:
            reasons.append(f"Low OCR confidence ({conf:.2f}); verify against the physical packet.")
        cells.append(
            ExtractedNutrientCell(
                key=key,
                label=label,
                value_per_100g=val100,
                value_per_serving=raw_srv.get(key),
                unit=unit,
                derived=is_derived,
                confidence=conf,
                needs_review=bool(reasons),
                review_reason=" ".join(reasons) if reasons else None,
            )
        )

    if any(c.needs_review for c in cells) and not validation.needs_review:
        validation = validation.model_copy(update={"needs_review": True})

    return cells, validation


def extract_table_with_gemini(
    image_bytes: bytes,
    *,
    mime_type: str = "image/jpeg",
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    bbox: Optional[BoundingBox] = None,
    extra_notes: Optional[list[str]] = None,
) -> TableExtractResponse:
    """Call Gemini Vision REST API with strict JSON schema output for transcription only."""
    key = (api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")).strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")
    chosen_model = (model if model is not None else os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)).strip() or DEFAULT_GEMINI_MODEL
    safe_mime = mime_type if mime_type and mime_type.startswith("image/") else "image/jpeg"

    payload: dict[str, Any] = {
        "contents": [
            {
                "parts": [
                    {"text": GEMINI_PROMPT},
                    {
                        "inlineData": {
                            "mimeType": safe_mime,
                            "data": base64.b64encode(image_bytes).decode("ascii"),
                        }
                    },
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
            "responseSchema": GEMINI_RESPONSE_SCHEMA,
        },
    }

    url = f"{GEMINI_API_BASE}/{chosen_model}:generateContent"
    with httpx.Client(timeout=35.0) as client:
        resp = client.post(url, params={"key": key}, json=payload)
        resp.raise_for_status()
        body = resp.json()

    candidates = body.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini Vision returned no candidates.")
    parts = ((candidates[0].get("content") or {}).get("parts") or [])
    raw_json_text = "".join(str(p.get("text", "")) for p in parts).strip()
    if not raw_json_text:
        raise ValueError("Gemini Vision returned an empty response body.")

    parsed = json.loads(raw_json_text)
    if not isinstance(parsed, dict):
        raise ValueError("Gemini Vision response was not a JSON object.")

    serving_g = _to_optional_float(parsed.get("serving_size_g"))
    columns = [str(c) for c in (parsed.get("columns_present") or []) if str(c).strip()]
    raw_100: dict[str, Optional[float]] = {k: None for k, _, _, _ in NUTRIENT_SPECS}
    raw_srv: dict[str, Optional[float]] = {k: None for k, _, _, _ in NUTRIENT_SPECS}
    confidences: dict[str, Optional[float]] = {k: None for k, _, _, _ in NUTRIENT_SPECS}

    for item in parsed.get("nutrients") or []:
        if not isinstance(item, dict):
            continue
        nkey = str(item.get("key", "")).strip()
        if nkey not in VALID_NUTRIENT_KEYS:
            continue
        raw_100[nkey] = _to_optional_float(item.get("value_per_100g"))
        raw_srv[nkey] = _to_optional_float(item.get("value_per_serving"))
        confidences[nkey] = _to_optional_float(item.get("confidence"))

    notes = list(extra_notes or [])
    notes.extend(str(n) for n in (parsed.get("legibility_notes") or []) if str(n).strip())

    cells, validation = _build_cells_and_validate(
        raw_100=raw_100,
        raw_srv=raw_srv,
        confidences=confidences,
        serving_g=serving_g,
        columns=columns,
    )

    return TableExtractResponse(
        backend_used="gemini_vision",
        extraction_source="gemini_vision",
        table_detected=bool(parsed.get("table_detected", False)),
        bbox=bbox,
        serving_size_g=serving_g,
        columns_present=columns or ["per_100g_assumed"],
        nutrients=cells,
        ingredients_text=str(parsed.get("ingredients_text") or "").strip(),
        allergen_statement=str(parsed.get("allergen_statement") or "").strip(),
        legibility_notes=notes,
        validation=validation,
        raw_text=raw_json_text,
    )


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

        blur_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        mean_lum = float(gray.mean())
        if blur_var < 60.0:
            notes.append("Image appears slightly blurry; double-check digits in the editable table.")
        if mean_lum < 75.0:
            notes.append("Low lighting detected; retaking under brighter light may improve OCR.")
        elif mean_lum > 225.0:
            notes.append("High glare detected on packet; angle the camera slightly to reduce reflections.")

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

        return (best_box is not None), best_box, notes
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
    """Parse local OCR text into structured per-100g/per-serving nutrient cells + validation."""
    notes = list(legibility_notes or [])
    columns = _detect_columns(raw_text)
    lines = [ln.strip() for ln in (raw_text or "").splitlines() if ln.strip()]

    serving_g: Optional[float] = None
    sm = re.search(r"serving\s*size\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*(?:g|ml)\b", raw_text, flags=re.IGNORECASE)
    if sm:
        serving_g = float(sm.group(1).replace(",", "."))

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
                else:
                    extracted_100[key] = nums[0]

    cells, validation = _build_cells_and_validate(
        raw_100=extracted_100,
        raw_srv=extracted_srv,
        confidences={k: None for k, _, _, _ in NUTRIENT_SPECS},
        serving_g=serving_g,
        columns=columns,
    )

    detected = table_detected or (len([c for c in cells if c.value_per_100g is not None]) >= 3)
    return TableExtractResponse(
        backend_used=backend_used,
        extraction_source=backend_used,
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


def extract_table_from_image(image_bytes: bytes, mime_type: str = "image/jpeg") -> TableExtractResponse:
    """Extract nutrition table using Gemini Vision when GEMINI_API_KEY is set, else local OCR fallback."""
    table_detected, bbox, notes = _detect_table_bbox(image_bytes)
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()

    if gemini_key and image_bytes:
        try:
            return extract_table_with_gemini(
                image_bytes,
                mime_type=mime_type,
                api_key=gemini_key,
                bbox=bbox,
                extra_notes=notes,
            )
        except Exception as exc:  # noqa: BLE001
            notes.append(
                f"Gemini Vision OCR failed ({exc}). Falling back to local OCR / manual review."
            )
    elif not gemini_key:
        notes.append(
            "GEMINI_API_KEY is not configured; using local OCR / manual fallback. "
            "Set GEMINI_API_KEY in .env for higher accuracy on Indian nutrition tables."
        )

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
