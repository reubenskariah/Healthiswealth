"""Plug-in OCR interface and deterministic label-text parser.

Strict rule: OCR extracts raw text only. An optional vision API extracts raw
label JSON for user review and never performs medical safety scoring.
"""

from __future__ import annotations

import io
import os
import re
from abc import ABC, abstractmethod
from typing import Optional

from engine.models import ConfirmedLabel, NutritionPer100g, OcrExtractResponse


class BaseOcrBackend(ABC):
    name: str = "base"

    @abstractmethod
    def extract_text(self, image_bytes: bytes) -> str:
        raise NotImplementedError


class TesseractOcrBackend(BaseOcrBackend):
    name = "tesseract"

    def extract_text(self, image_bytes: bytes) -> str:
        import pytesseract  # type: ignore[import-not-found]
        from PIL import Image

        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        return pytesseract.image_to_string(img)


class PaddleOcrBackend(BaseOcrBackend):
    name = "paddleocr"

    def extract_text(self, image_bytes: bytes) -> str:
        import numpy as np
        from paddleocr import PaddleOCR  # type: ignore[import-not-found]
        from PIL import Image

        img = np.array(Image.open(io.BytesIO(image_bytes)).convert("RGB"))
        ocr = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
        result = ocr.ocr(img, cls=True)
        lines: list[str] = []
        for page in result or []:
            for item in page or []:
                lines.append(item[1][0])
        return "\n".join(lines)


class EasyOcrBackend(BaseOcrBackend):
    name = "easyocr"

    def extract_text(self, image_bytes: bytes) -> str:
        import easyocr  # type: ignore[import-not-found]
        import numpy as np
        from PIL import Image

        img = np.array(Image.open(io.BytesIO(image_bytes)).convert("RGB"))
        reader = easyocr.Reader(["en"], gpu=False)
        results = reader.readtext(img, detail=0)
        return "\n".join(results)


class StubOcrBackend(BaseOcrBackend):
    name = "manual_fallback"

    def extract_text(self, image_bytes: bytes) -> str:  # noqa: ARG002
        return ""


def get_ocr_backend() -> tuple[BaseOcrBackend, list[str]]:
    """Select configured OCR backend, falling back safely if optional deps are absent."""
    preferred = os.getenv("OCR_BACKEND", "auto").strip().lower()
    warnings: list[str] = []

    candidates: list[str]
    if preferred in {"tesseract", "paddleocr", "easyocr"}:
        candidates = [preferred]
    else:
        candidates = ["tesseract", "paddleocr", "easyocr"]

    for name in candidates:
        try:
            if name == "tesseract":
                import pytesseract  # noqa: F401

                return TesseractOcrBackend(), warnings
            if name == "paddleocr":
                import paddleocr  # noqa: F401

                return PaddleOcrBackend(), warnings
            if name == "easyocr":
                import easyocr  # noqa: F401

                return EasyOcrBackend(), warnings
        except ImportError:
            continue

    warnings.append(
        "No local OCR binary (Tesseract/PaddleOCR/EasyOCR) is available in this runtime. "
        "Please enter or paste the packet text below before clicking Check Product."
    )
    return StubOcrBackend(), warnings


def _find_number(pattern: str, text: str) -> Optional[float]:
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if not match:
        return None
    raw = match.group(1).replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        return None


def parse_label_text(raw_text: str) -> ConfirmedLabel:
    """Deterministically extract editable label fields from raw OCR text."""
    normalized = re.sub(r"[ \t]+", " ", raw_text or "")

    # Ingredients block
    ing_match = re.search(
        r"ingredients?\s*[:\-]?\s*(.+?)(?:\n\s*(?:nutrition|allergen|contains|storage|manufactured|best before|net weight)|$)",
        normalized,
        flags=re.IGNORECASE | re.DOTALL,
    )
    ingredients_text = ing_match.group(1).replace("\n", " ").strip() if ing_match else ""

    # Allergen declaration block
    all_match = re.search(
        r"(?:allergen(?:s| advice| information)?|contains)\s*[:\-]\s*(.+?)(?:\n|$)",
        normalized,
        flags=re.IGNORECASE,
    )
    allergen_text = all_match.group(1).strip() if all_match else ""

    # Serving size
    serving_g = _find_number(r"serving\s*size\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*g\b", normalized) or 30.0

    # Sodium (handle mg or g salt)
    sodium_mg = _find_number(r"sodium\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*mg\b", normalized)
    if sodium_mg is None:
        salt_g = _find_number(r"salt\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*g\b", normalized)
        if salt_g is not None:
            sodium_mg = round(salt_g * 400.0, 1)

    nutrition = NutritionPer100g(
        energy_kcal=_find_number(r"(?:energy|calories)\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*kcal\b", normalized),
        sodium_mg=sodium_mg,
        added_sugar_g=_find_number(r"added\s*sugars?\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*g\b", normalized),
        total_sugar_g=_find_number(r"(?:total\s*)?sugars?\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*g\b", normalized),
        saturated_fat_g=_find_number(r"saturated\s*fat(?:ty\s*acids)?\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*g\b", normalized),
        trans_fat_g=_find_number(r"trans\s*fat(?:ty\s*acids)?\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*g\b", normalized),
        potassium_mg=_find_number(r"potassium\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*mg\b", normalized),
        phosphorus_mg=_find_number(r"phosphorus\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*mg\b", normalized),
        protein_g=_find_number(r"protein\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*g\b", normalized),
        fiber_g=_find_number(r"(?:dietary\s*)?fib(?:er|re)\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*g\b", normalized),
    )

    return ConfirmedLabel(
        product_name="Scanned Packet (Verify Fields)",
        serving_size_g=serving_g,
        ingredients_text=ingredients_text,
        allergen_declaration_text=allergen_text,
        nutrition_per_100g=nutrition,
        source="ocr",
    )


def extract_label_from_image(image_bytes: bytes) -> OcrExtractResponse:
    backend, warnings = get_ocr_backend()
    raw_text = ""
    if image_bytes:
        try:
            raw_text = backend.extract_text(image_bytes)
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"OCR backend '{backend.name}' failed: {exc}. Enter values manually below.")

    label = parse_label_text(raw_text)
    if not raw_text.strip() and not warnings:
        warnings.append("No text detected in image. Try a sharper, well-lit photo or edit the fields manually.")

    return OcrExtractResponse(
        backend_used=backend.name,
        raw_text=raw_text,
        label=label,
        warnings=warnings,
    )
