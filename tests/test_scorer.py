"""Unit and integration tests for Healthiswealth v2 (unittest + pytest compatible)."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from data_pipeline.harvest import check_domain_policy, load_allowlist
from engine.featurizer import sample_ordered_simplex
from engine.main import app
from engine.models import BasketItem, ConfirmedLabel, NutritionPer100g, UserProfile
from engine.ocr import parse_label_text
from engine.ocr_table import parse_structured_table
from engine.parser import extract_all_ins_codes, parse_ingredient_tree
from engine.scorer import analyze_basket, analyze_product
from engine.scorer_ml import get_trained_scorer
from engine.table_validator import validate_nutrition_cells

FIXTURES_PATH = Path(__file__).resolve().parent / "fixtures" / "indian_foods.json"


class TestHealthiswealthV2(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixtures = json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))["products"]

    def test_allowlist_blocks_untrusted_domains(self) -> None:
        allowlist = load_allowlist()
        self.assertTrue(check_domain_policy("https://www.fssai.gov.in/cms/doc.php", allowlist)[0])
        self.assertTrue(check_domain_policy("https://pubmed.ncbi.nlm.nih.gov/38490803/", allowlist)[0])
        self.assertFalse(check_domain_policy("https://www.healthline.com/nutrition/sugar", allowlist)[0])
        self.assertFalse(check_domain_policy("https://www.researchgate.net/publication/123", allowlist)[0])
        self.assertFalse(check_domain_policy("https://www.biorxiv.org/content/10.1101/123", allowlist)[0])
        self.assertFalse(check_domain_policy("https://efsa.onlinelibrary.wiley.com/doi/123", allowlist)[0])

    def test_recursive_compound_ingredient_parsing(self) -> None:
        text = (
            "Refined wheat flour (maida), "
            "Masala Seasoning [Spices (Turmeric, Cumin), Salt, Flavour Enhancer (INS 621), Potassium Chloride (INS 508)], "
            "Antioxidant (INS 319)"
        )
        tree = parse_ingredient_tree(text)
        self.assertEqual(len(tree), 3)
        self.assertEqual(tree[1].rank, 2)
        self.assertTrue(len(tree[1].children) >= 3)
        codes = extract_all_ins_codes(text)
        self.assertIn("INS 621", codes)
        self.assertIn("INS 508", codes)
        self.assertIn("INS 319", codes)

    def test_simplex_mass_conservation_and_order(self) -> None:
        bounds = sample_ordered_simplex(5, declared_pcts={1: 40.0}, n_samples=200)
        self.assertEqual(len(bounds), 5)
        self.assertAlmostEqual(bounds[0].low_pct, 40.0, places=2)
        self.assertAlmostEqual(bounds[0].high_pct, 40.0, places=2)
        # Median weights must be monotonically non-increasing for free slots
        for i in range(1, 4):
            self.assertGreaterEqual(bounds[i].median_pct, bounds[i + 1].median_pct)
        # Total median mass must stay near 100%
        total_med = sum(b.median_pct for b in bounds)
        self.assertTrue(92.0 <= total_med <= 108.0)

    def test_table_validator_sanity_and_derivation(self) -> None:
        res, vals = validate_nutrition_cells(
            energy_kcal=600,
            protein_g=5,
            carbs_g=40,
            total_sugar_g=10,
            added_sugar_g=15,
            total_fat_g=10,
            saturated_fat_g=8,
            trans_fat_g=4,
            salt_g=2.0,
            sodium_mg=None,
        )
        self.assertTrue(res.needs_review)
        self.assertIn("sodium_mg", res.derived_fields)
        self.assertAlmostEqual(vals["sodium_mg"] or 0.0, 800.0, places=1)
        fields = {i.field for i in res.issues}
        self.assertIn("added_sugar_g", fields)
        self.assertIn("saturated_fat_g", fields)
        self.assertIn("energy_kcal", fields)

    def test_ocr_extract_table_preserves_nulls(self) -> None:
        raw = """
        Serving Size: 30 g
        Nutrition Information (per 100 g) (per serving)
        Energy: 400 kcal 120 kcal
        Protein: 8 g 2.4 g
        Sodium: 500 mg 150 mg
        Ingredients: Whole wheat, salt
        """
        parsed = parse_structured_table(raw)
        self.assertTrue(parsed.table_detected)
        self.assertEqual(parsed.serving_size_g, 30.0)
        by_key = {c.key: c for c in parsed.nutrients}
        self.assertEqual(by_key["sodium_mg"].value_per_100g, 500.0)
        # Unprinted nutrient must stay None (never 0)
        self.assertIsNone(by_key["potassium_mg"].value_per_100g)
        self.assertIsNone(by_key["phosphorus_mg"].value_per_100g)

    def test_pku_g6pd_celiac_ckd_and_vanaspati_gates(self) -> None:
        # PKU
        r_pku = analyze_product(
            UserProfile(weight_kg=60, sex="female", conditions=["pku"]),
            ConfirmedLabel(product_name="Diet Soda", serving_size_g=250, ingredients_text="Water, aspartame (INS 951)"),
        )
        self.assertEqual(r_pku.verdict, "AVOID")
        self.assertIsNone(r_pku.safe_portion)
        self.assertEqual(r_pku.ml_risk_band, "blocked")

        # G6PD
        r_g6pd = analyze_product(
            UserProfile(weight_kg=65, sex="male", conditions=["g6pd"]),
            ConfirmedLabel(product_name="Bean Bar", serving_size_g=50, ingredients_text="Oats, faba bean protein"),
        )
        self.assertEqual(r_g6pd.verdict, "AVOID")

        # Celiac >20 ppm
        r_cel = analyze_product(
            UserProfile(weight_kg=55, sex="female", conditions=["celiac"]),
            ConfirmedLabel(
                product_name="Atta Cookie",
                serving_size_g=30,
                ingredients_text="Atta, sugar",
                nutrition_per_100g=NutritionPer100g(gluten_ppm=45),
            ),
        )
        self.assertEqual(r_cel.verdict, "AVOID")

        # CKD + ARB + nested INS 508 in Indian noodle fixture
        noodles = ConfirmedLabel(**self.fixtures[0])
        r_ckd = analyze_product(
            UserProfile(weight_kg=68, sex="male", conditions=["ckd"], medications=["telmisartan (ARB)"]),
            noodles,
        )
        self.assertEqual(r_ckd.verdict, "AVOID")
        self.assertTrue(any(g.code == "CKD_RAAS_INS508" for g in r_ckd.hard_gates))

        # Vanaspati fixture for heart disease user
        khari = ConfirmedLabel(**self.fixtures[2])
        r_van = analyze_product(UserProfile(weight_kg=70, sex="male", conditions=["heart_disease"]), khari)
        self.assertEqual(r_van.verdict, "AVOID")
        self.assertTrue(any(g.code == "VANASPATI_TRANS_FAT" for g in r_van.hard_gates))

    def test_indian_allergen_blind_spot_and_no_substring_fp(self) -> None:
        achar = ConfirmedLabel(**self.fixtures[1])
        r = analyze_product(UserProfile(weight_kg=65, sex="male", allergies=["sesame", "mustard"]), achar)
        self.assertEqual(r.verdict, "AVOID")
        self.assertTrue(len(r.allergen_hazard_quotients) >= 2)
        for gate in r.hard_gates:
            self.assertIn("FSSAI Blind Spot", gate.fssai_blind_spot_warning or "")

        clean = ConfirmedLabel(
            product_name="Lentil Grain Bowl",
            serving_size_g=100,
            ingredients_text="Red lentil, whole grain rice, eggplant, olive oil",
            nutrition_per_100g=NutritionPer100g(sodium_mg=120, added_sugar_g=0, saturated_fat_g=1, trans_fat_g=0),
        )
        r_clean = analyze_product(UserProfile(weight_kg=65, sex="male", allergies=["sesame", "mustard", "egg"]), clean)
        self.assertEqual(r_clean.verdict, "OK_IN_MODERATION")

    def test_monotonic_ml_invariant(self) -> None:
        scorer = get_trained_scorer()
        self.assertGreater(scorer.group_cv_auc, 0.85)
        low_vec = np.array([10.0, 5.0, 5.0, 0.0, 0.0, 5.0, 0.0, 0.0, 0.0, 0.0])
        high_vec = np.array([100.0, 80.0, 60.0, 30.0, 40.0, 30.0, 2.0, 1.0, 0.2, 1.0])
        self.assertLessEqual(scorer.predict_risk(low_vec), scorer.predict_risk(high_vec))

    def test_unseen_ingredient_and_missing_weight_fallback(self) -> None:
        label = ConfirmedLabel(
            product_name="Mystery Local Pack",
            serving_size_g=40,
            ingredients_text="Amaranth, jaggery, exotic herb extract xyz-99",
            nutrition_per_100g=NutritionPer100g(),
        )
        r = analyze_product(UserProfile(weight_kg=None, sex="female"), label)
        self.assertTrue(r.weight_fallback_used)
        self.assertEqual(r.weight_used_kg, 55.0)
        self.assertTrue(all(nf.status == "missing" for nf in r.nutrient_flags))
        self.assertIsNotNone(r.safe_portion)

    def test_basket_accumulation_and_swaps(self) -> None:
        profile = UserProfile(weight_kg=65, sex="male", conditions=["hypertension"])
        noodles = ConfirmedLabel(**self.fixtures[0])
        achar = ConfirmedLabel(**self.fixtures[1])
        res = analyze_basket(
            profile,
            [BasketItem(label=noodles, grams=100), BasketItem(label=achar, grams=30)],
        )
        self.assertEqual(res.item_count, 2)
        na_total = next(t for t in res.nutrient_totals if t.nutrient == "sodium_mg")
        # 1120 + 585 = 1705 mg point (> 1500 mg hypertension budget)
        self.assertAlmostEqual(na_total.total_point, 1705.0, places=1)
        self.assertEqual(na_total.status, "high")
        self.assertTrue(any(s.limiting_nutrient == "Sodium" for s in res.swap_suggestions))

    def test_api_endpoints_v2(self) -> None:
        client = TestClient(app)
        self.assertEqual(client.get("/health").status_code, 200)
        self.assertEqual(client.get("/api/corpus/summary").json()["active_records"], 39)
        mi = client.get("/api/model/info")
        self.assertEqual(mi.status_code, 200)
        self.assertGreater(mi.json()["group_cv_auc"], 0.85)

        b_resp = client.post(
            "/api/basket/analyze",
            json={
                "profile": {"weight_kg": 65, "sex": "male", "conditions": ["diabetes"]},
                "items": [{"label": self.fixtures[3], "grams": 50}],
            },
        )
        self.assertEqual(b_resp.status_code, 200)
        self.assertEqual(b_resp.json()["overall_verdict"], "AVOID")  # INS 127 active revocation

    def test_legacy_ocr_text_parser(self) -> None:
        raw = "Serving Size: 40 g\nIngredients: Oats, honey.\nSodium: 200 mg\nAdded Sugars: 8 g"
        parsed = parse_label_text(raw)
        self.assertEqual(parsed.serving_size_g, 40.0)
        self.assertEqual(parsed.nutrition_per_100g.sodium_mg, 200.0)


if __name__ == "__main__":
    unittest.main()
