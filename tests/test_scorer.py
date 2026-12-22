"""Deterministic scoring engine unit tests (compatible with both pytest and unittest)."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from engine.main import app
from engine.models import ConfirmedLabel, NutritionPer100g, UserProfile
from engine.ocr import parse_label_text
from engine.scorer import analyze_product


class TestDeterministicScorer(unittest.TestCase):
    def test_pku_hard_avoid_aspartame(self) -> None:
        profile = UserProfile(weight_kg=60, sex="female", conditions=["pku"])
        label = ConfirmedLabel(
            product_name="Zero-Sugar Cola",
            serving_size_g=330,
            ingredients_text="Carbonated water, caramel colour, phosphoric acid (INS 338), aspartame (INS 951)",
            nutrition_per_100g=NutritionPer100g(sodium_mg=10, added_sugar_g=0, saturated_fat_g=0, trans_fat_g=0),
        )
        res = analyze_product(profile, label)
        self.assertEqual(res.verdict, "AVOID")
        self.assertIsNone(res.safe_portion)
        self.assertTrue(any(g.code == "PKU_ASPARTAME" for g in res.hard_gates))
        self.assertTrue(any(c.id == "PKU-ASPARTAME-PHE" for c in res.evidence))

    def test_g6pd_hard_avoid_fava_beans(self) -> None:
        profile = UserProfile(weight_kg=65, sex="male", conditions=["g6pd"])
        label = ConfirmedLabel(
            product_name="Plant Protein Bar",
            serving_size_g=50,
            ingredients_text="Dates, oats, faba bean protein isolate, cocoa powder",
            nutrition_per_100g=NutritionPer100g(sodium_mg=120, added_sugar_g=4, saturated_fat_g=2, trans_fat_g=0),
        )
        res = analyze_product(profile, label)
        self.assertEqual(res.verdict, "AVOID")
        self.assertIsNone(res.safe_portion)
        self.assertTrue(any(g.code == "G6PD_FAVA_BEAN" for g in res.hard_gates))
        self.assertTrue(any(c.id == "LUZZATTO-G6PD-2018" for c in res.evidence))

    def test_celiac_hard_avoid_gluten_and_ppm_tracking(self) -> None:
        profile = UserProfile(weight_kg=55, sex="female", conditions=["celiac"])
        label = ConfirmedLabel(
            product_name="Digestive Biscuit",
            serving_size_g=30,
            ingredients_text="Whole wheat flour (atta), palm oil, sugar, salt",
            nutrition_per_100g=NutritionPer100g(sodium_mg=320, added_sugar_g=16, gluten_ppm=45),
        )
        res = analyze_product(profile, label)
        self.assertEqual(res.verdict, "AVOID")
        self.assertIsNone(res.safe_portion)
        self.assertTrue(any(g.code == "CELIAC_GLUTEN" for g in res.hard_gates))
        self.assertAlmostEqual(res.celiac_exposure_mg_per_serving or 0.0, 1.35, places=2)

    def test_celiac_trace_budget_10_to_50_mg(self) -> None:
        profile = UserProfile(weight_kg=60, sex="male", conditions=["celiac"])
        # 18 ppm * 600 g / 1000 = 10.8 mg gluten (<=20 ppm, but >=10 mg/serving)
        label = ConfirmedLabel(
            product_name="Gluten-Free Bulk Porridge",
            serving_size_g=600,
            ingredients_text="Rice flour, sugar, salt",
            nutrition_per_100g=NutritionPer100g(sodium_mg=20, added_sugar_g=2, gluten_ppm=18),
        )
        res = analyze_product(profile, label)
        self.assertEqual(res.verdict, "CAUTION_LIMIT")
        self.assertTrue(any(g.code == "CELIAC_TRACE_BUDGET" for g in res.hard_gates))
        self.assertAlmostEqual(res.celiac_exposure_mg_per_serving or 0.0, 10.8, places=2)

    def test_banned_additives_e171_and_e127(self) -> None:
        profile = UserProfile(weight_kg=65, sex="male")
        label = ConfirmedLabel(
            product_name="Coated Candy",
            serving_size_g=20,
            ingredients_text="Sugar, glucose syrup, titanium dioxide (E171), FD&C Red No. 3 (INS 127)",
            nutrition_per_100g=NutritionPer100g(added_sugar_g=70),
        )
        res = analyze_product(profile, label)
        self.assertEqual(res.verdict, "AVOID")
        self.assertIsNone(res.safe_portion)
        codes = {g.code for g in res.hard_gates}
        self.assertIn("BAN_E171_TIO2", codes)
        self.assertIn("BAN_E127_RED3", codes)

    def test_indian_allergen_aliases_and_fssai_blind_spot(self) -> None:
        profile = UserProfile(weight_kg=65, sex="male", allergies=["sesame", "mustard"])
        label = ConfirmedLabel(
            product_name="Regional Pickle Mix",
            serving_size_g=20,
            ingredients_text="Raw mango, sarson oil, til seeds, salt, turmeric",
            nutrition_per_100g=NutritionPer100g(sodium_mg=1800),
        )
        res = analyze_product(profile, label)
        self.assertEqual(res.verdict, "AVOID")
        codes = {g.code for g in res.hard_gates}
        self.assertIn("ALLERGEN_SESAME", codes)
        self.assertIn("ALLERGEN_MUSTARD", codes)
        for gate in res.hard_gates:
            self.assertIsNotNone(gate.fssai_blind_spot_warning)
            self.assertIn("FSSAI Blind Spot", gate.fssai_blind_spot_warning or "")

    def test_no_false_positive_substring_allergens(self) -> None:
        profile = UserProfile(weight_kg=65, sex="male", allergies=["sesame", "mustard", "egg"])
        label = ConfirmedLabel(
            product_name="Spiced Lentil Grain Bowl",
            serving_size_g=100,
            ingredients_text="Red lentil, whole grain rice, eggplant, olive oil, sea salt",
            nutrition_per_100g=NutritionPer100g(sodium_mg=150, added_sugar_g=0, saturated_fat_g=1, trans_fat_g=0),
        )
        res = analyze_product(profile, label)
        self.assertEqual(res.verdict, "OK_IN_MODERATION")
        self.assertEqual(len(res.hard_gates), 0)

    def test_ckd_raas_ins508_hyperkalemia_gate(self) -> None:
        profile = UserProfile(
            weight_kg=68,
            sex="male",
            conditions=["ckd"],
            medications=["telmisartan (ARB)"],
        )
        label = ConfirmedLabel(
            product_name="Low-Sodium Chips",
            serving_size_g=30,
            ingredients_text="Potato, sunflower oil, salt substitute (INS 508 potassium chloride), spices",
            nutrition_per_100g=NutritionPer100g(sodium_mg=180, potassium_mg=900, saturated_fat_g=2, trans_fat_g=0),
        )
        res = analyze_product(profile, label)
        self.assertEqual(res.verdict, "AVOID")
        self.assertIsNone(res.safe_portion)
        self.assertTrue(any(g.code == "CKD_RAAS_INS508" for g in res.hard_gates))

    def test_diabetes_added_sugar_budget_and_tolerance_band(self) -> None:
        profile = UserProfile(weight_kg=70, sex="male", conditions=["diabetes"])
        label = ConfirmedLabel(
            product_name="Flavoured Yogurt",
            serving_size_g=100,
            ingredients_text="Milk, added sugar, mango pulp",
            nutrition_per_100g=NutritionPer100g(sodium_mg=50, added_sugar_g=12, saturated_fat_g=1.5, trans_fat_g=0),
        )
        res = analyze_product(profile, label)
        sugar_flag = next(f for f in res.nutrient_flags if f.nutrient == "added_sugar_g")
        self.assertEqual(sugar_flag.daily_budget, 25.0)
        self.assertAlmostEqual(sugar_flag.per_serving_low or 0.0, 10.8, places=2)
        self.assertAlmostEqual(sugar_flag.per_serving_high or 0.0, 14.4, places=2)
        self.assertEqual(sugar_flag.status, "high")
        self.assertEqual(res.verdict, "CAUTION_LIMIT")
        self.assertIsNotNone(res.safe_portion)

    def test_hypertension_sodium_budget_and_safe_portion(self) -> None:
        profile = UserProfile(weight_kg=72, sex="male", conditions=["hypertension"])
        label = ConfirmedLabel(
            product_name="Instant Noodles",
            serving_size_g=70,
            ingredients_text="Refined wheat flour, palm oil, salt, spices",
            nutrition_per_100g=NutritionPer100g(sodium_mg=1100, added_sugar_g=2, saturated_fat_g=8, trans_fat_g=0),
        )
        res = analyze_product(profile, label)
        sod = next(f for f in res.nutrient_flags if f.nutrient == "sodium_mg")
        self.assertEqual(sod.daily_budget, 1500.0)
        self.assertEqual(sod.status, "high")
        self.assertEqual(res.verdict, "CAUTION_LIMIT")
        self.assertIsNotNone(res.safe_portion)
        # 1500 * 0.33 / (1100 * 1.2 / 100) = 37.5 g
        self.assertAlmostEqual(res.safe_portion.max_grams, 37.5, places=1)

    def test_missing_weight_icmr_nin_2020_fallbacks(self) -> None:
        label = ConfirmedLabel(
            product_name="Diet Drink",
            serving_size_g=200,
            ingredients_text="Water, citric acid, aspartame (INS 951)",
            nutrition_per_100g=NutritionPer100g(sodium_mg=5, added_sugar_g=0, saturated_fat_g=0, trans_fat_g=0),
        )
        res_male = analyze_product(UserProfile(weight_kg=None, sex="male"), label)
        res_female = analyze_product(UserProfile(weight_kg=None, sex="female"), label)
        self.assertTrue(res_male.weight_fallback_used)
        self.assertEqual(res_male.weight_used_kg, 65.0)
        self.assertIn("65 kg", res_male.weight_fallback_note or "")
        self.assertTrue(res_female.weight_fallback_used)
        self.assertEqual(res_female.weight_used_kg, 55.0)
        self.assertIn("55 kg", res_female.weight_fallback_note or "")

    def test_ordered_simplex_additive_bounds(self) -> None:
        profile = UserProfile(weight_kg=60, sex="male")
        label = ConfirmedLabel(
            product_name="Soda",
            serving_size_g=100,
            ingredients_text="Water, sugar, citric acid, sodium benzoate (INS 211)",
            nutrition_per_100g=NutritionPer100g(added_sugar_g=5),
        )
        res = analyze_product(profile, label)
        e211 = next(a for a in res.additive_flags if a.ins_code == "INS 211")
        self.assertEqual(e211.ingredient_rank, 4)
        self.assertAlmostEqual(e211.estimated_weight_pct_high or 0.0, 25.0, places=1)
        self.assertFalse(e211.exact_ppm_provided)
        self.assertIn("Ordered-simplex", e211.uncertainty_note)

    def test_ocr_text_parser(self) -> None:
        raw = """
        Serving Size: 40 g
        Ingredients: Whole grain oats, honey, almonds, salt.
        Allergens: Tree nuts
        Energy: 380 kcal
        Sodium: 220 mg
        Added Sugars: 10 g
        Saturated Fat: 1.5 g
        Trans Fat: 0 g
        Protein: 11 g
        """
        parsed = parse_label_text(raw)
        self.assertEqual(parsed.serving_size_g, 40.0)
        self.assertIn("Whole grain oats", parsed.ingredients_text)
        self.assertEqual(parsed.nutrition_per_100g.sodium_mg, 220.0)
        self.assertEqual(parsed.nutrition_per_100g.added_sugar_g, 10.0)
        self.assertEqual(parsed.nutrition_per_100g.saturated_fat_g, 1.5)

    def test_api_smoke(self) -> None:
        client = TestClient(app)
        h = client.get("/health")
        self.assertEqual(h.status_code, 200)
        self.assertEqual(h.json()["status"], "ok")

        corpus = client.get("/api/corpus/summary")
        self.assertEqual(corpus.status_code, 200)
        self.assertEqual(corpus.json()["active_records"], 39)

        payload = {
            "profile": {"weight_kg": 65, "sex": "male", "conditions": ["pku"]},
            "label": {
                "product_name": "Diet Soda",
                "serving_size_g": 250,
                "ingredients_text": "Water, aspartame (INS 951)",
                "nutrition_per_100g": {"sodium_mg": 10, "added_sugar_g": 0},
            },
        }
        resp = client.post("/api/scan/analyze", json=payload)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["verdict"], "AVOID")


if __name__ == "__main__":
    unittest.main()
