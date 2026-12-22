"""Unit tests for Gemini Vision OCR table extraction, null preservation, and fallback."""

from __future__ import annotations

import json
import os
import unittest
from unittest.mock import MagicMock, patch

import httpx

from engine.ocr_table import extract_table_from_image, extract_table_with_gemini


def _make_gemini_http_response(payload_dict: dict) -> MagicMock:
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "candidates": [
            {
                "content": {
                    "parts": [{"text": json.dumps(payload_dict)}],
                }
            }
        ]
    }
    return mock_resp


class TestGeminiOcrTable(unittest.TestCase):
    def test_gemini_vision_null_preservation_and_validation(self) -> None:
        mock_payload = {
            "table_detected": True,
            "serving_size_g": 70,
            "columns_present": ["per_100g", "per_serving", "pct_rda"],
            "nutrients": [
                {"key": "energy_kcal", "value_per_100g": 450, "value_per_serving": 315, "unit": "kcal", "confidence": 0.96},
                {"key": "protein_g", "value_per_100g": 8.0, "value_per_serving": 5.6, "unit": "g", "confidence": 0.95},
                {"key": "carbs_g", "value_per_100g": 60.0, "value_per_serving": 42.0, "unit": "g", "confidence": 0.94},
                {"key": "total_sugar_g", "value_per_100g": 4.0, "value_per_serving": 2.8, "unit": "g", "confidence": 0.92},
                {"key": "added_sugar_g", "value_per_100g": 6.5, "value_per_serving": 4.5, "unit": "g", "confidence": 0.88},
                {"key": "total_fat_g", "value_per_100g": 15.0, "value_per_serving": 10.5, "unit": "g", "confidence": 0.95},
                {"key": "saturated_fat_g", "value_per_100g": 7.5, "value_per_serving": 5.2, "unit": "g", "confidence": 0.52},
                {"key": "trans_fat_g", "value_per_100g": 0.0, "value_per_serving": 0.0, "unit": "g", "confidence": 0.9},
                {"key": "sodium_mg", "value_per_100g": None, "value_per_serving": None, "unit": "mg", "confidence": None},
                {"key": "salt_g", "value_per_100g": 2.5, "value_per_serving": 1.75, "unit": "g", "confidence": 0.91},
                {"key": "potassium_mg", "value_per_100g": None, "value_per_serving": None, "unit": "mg", "confidence": None},
                {"key": "phosphorus_mg", "value_per_100g": None, "value_per_serving": None, "unit": "mg", "confidence": None},
            ],
            "ingredients_text": "Refined wheat flour (maida), palm oil, iodized salt, spices, INS 621",
            "allergen_statement": "Contains wheat (gluten)",
            "legibility_notes": ["Slight glare near saturated fat row."],
        }

        mock_client = MagicMock()
        mock_client.__enter__.return_value.post.return_value = _make_gemini_http_response(mock_payload)

        with patch("engine.ocr_table.httpx.Client", return_value=mock_client):
            result = extract_table_with_gemini(b"\xff\xd8\xff\xe0fakejpeg", api_key="test-key-only")

        self.assertEqual(result.extraction_source, "gemini_vision")
        self.assertEqual(result.backend_used, "gemini_vision")
        self.assertTrue(result.table_detected)
        self.assertEqual(result.serving_size_g, 70.0)
        self.assertEqual(result.columns_present, ["per_100g", "per_serving", "pct_rda"])

        by_key = {c.key: c for c in result.nutrients}
        # Unprinted cells must stay None (never 0)
        self.assertIsNone(by_key["potassium_mg"].value_per_100g)
        self.assertIsNone(by_key["phosphorus_mg"].value_per_100g)
        # Sodium derived from salt_g * 400
        self.assertAlmostEqual(by_key["sodium_mg"].value_per_100g or 0.0, 1000.0, places=1)
        self.assertTrue(by_key["sodium_mg"].derived)
        # Validator flags added_sugar > total_sugar as needs_review
        self.assertTrue(result.validation.needs_review)
        self.assertTrue(by_key["added_sugar_g"].needs_review)
        # Low confidence cell (<0.65) flagged for review
        self.assertTrue(by_key["saturated_fat_g"].needs_review)
        self.assertIn("Low OCR confidence", by_key["saturated_fat_g"].review_reason or "")

    def test_fallback_when_gemini_key_unset(self) -> None:
        mock_backend = MagicMock()
        mock_backend.name = "manual_fallback"
        mock_backend.extract_text.return_value = ""

        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False),
            patch("engine.ocr_table.get_ocr_backend", return_value=(mock_backend, [])),
        ):
            res = extract_table_from_image(b"")

        self.assertEqual(res.extraction_source, "manual_fallback")
        self.assertTrue(any("GEMINI_API_KEY" in n for n in res.legibility_notes))

    def test_fallback_when_gemini_api_fails(self) -> None:
        mock_backend = MagicMock()
        mock_backend.name = "manual_fallback"
        mock_backend.extract_text.return_value = ""

        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}, clear=False),
            patch("engine.ocr_table.extract_table_with_gemini", side_effect=httpx.ConnectError("network down")),
            patch("engine.ocr_table.get_ocr_backend", return_value=(mock_backend, [])),
        ):
            res = extract_table_from_image(b"\xff\xd8\xff\xe0fakejpeg")

        self.assertEqual(res.extraction_source, "manual_fallback")
        self.assertTrue(any("Gemini Vision OCR failed" in n for n in res.legibility_notes))


if __name__ == "__main__":
    unittest.main()
