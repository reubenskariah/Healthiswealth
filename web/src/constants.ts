import type { ConfirmedLabel, UserProfile } from "./types";

export const NON_DIAGNOSTIC_NOTICE =
  "Non-Diagnostic Decision-Support Notice: Healthiswealth provides educational, rule-based screening grounded in published food regulations and clinical nutrition guidelines. It does not diagnose disease, prescribe treatment, or replace advice from your doctor, registered dietitian, or allergist. Always verify the physical packet before eating.";

export const PROFILE_STORAGE_KEY = "healthiswealth.profile.v1";

export const DEFAULT_PROFILE: UserProfile = {
  age: 30,
  weight_kg: null,
  sex: "male",
  pregnant: false,
  conditions: [],
  allergies: [],
  medications: [],
};

export const CONDITION_OPTIONS = [
  { id: "hypertension", label: "Hypertension (high blood pressure)", note: "Sodium limit tightened to 1500 mg/day" },
  { id: "diabetes", label: "Diabetes / prediabetes", note: "Added sugar limit set to 25 g/day" },
  { id: "ckd", label: "Chronic kidney disease (CKD)", note: "Tracks sodium, potassium, phosphorus, INS 508 & phosphates" },
  { id: "heart_disease", label: "Heart disease / high cholesterol", note: "Stricter sodium, saturated fat, and trans fat limits" },
  { id: "celiac", label: "Celiac disease", note: "Hard block on gluten (>20 ppm) and 10-50 mg/day tracking" },
  { id: "pku", label: "Phenylketonuria (PKU)", note: "Hard block on aspartame (INS 951)" },
  { id: "g6pd", label: "G6PD deficiency", note: "Hard block on fava beans (Vicia faba)" },
];

export const ALLERGY_OPTIONS = [
  { id: "peanut", label: "Peanut / groundnut", aliases: "moongphali, singdana", blindSpot: false },
  { id: "tree_nut", label: "Tree nuts", aliases: "badam, kaju, pista, akhrot", blindSpot: false },
  { id: "milk", label: "Milk / dairy", aliases: "whey, casein, ghee, paneer, mawa", blindSpot: false },
  { id: "egg", label: "Egg", aliases: "albumin, anda, lysozyme", blindSpot: false },
  { id: "gluten", label: "Wheat / gluten", aliases: "atta, maida, suji, rava, barley", blindSpot: false },
  { id: "soy", label: "Soy / soybean", aliases: "soya, tofu, soy lecithin", blindSpot: false },
  { id: "fish", label: "Fish", aliases: "machli, anchovy, surimi", blindSpot: false },
  { id: "crustaceans", label: "Crustaceans / shellfish", aliases: "prawn, shrimp, jhinga, crab", blindSpot: false },
  { id: "sulphite", label: "Sulphites", aliases: "INS 220-228, SO2", blindSpot: false },
  { id: "sesame", label: "Sesame", aliases: "til, ellu, gingelly, tahini", blindSpot: true },
  { id: "mustard", label: "Mustard", aliases: "rai, sarson, kadugu, mohri", blindSpot: true },
  { id: "celery", label: "Celery", aliases: "celeriac, celery salt", blindSpot: true },
  { id: "lupin", label: "Lupin", aliases: "lupin flour, lupine", blindSpot: true },
  { id: "mollusc", label: "Molluscs", aliases: "squid, clam, oyster, mussel", blindSpot: true },
];

export const MEDICATION_OPTIONS = [
  { id: "ACEi", label: "ACE inhibitor (e.g., ramipril, enalapril, lisinopril)" },
  { id: "ARB", label: "ARB (e.g., telmisartan, losartan, valsartan)" },
  { id: "finerenone", label: "Finerenone (non-steroidal MRA)" },
];

export const SAMPLE_LABELS: { name: string; tag: string; label: ConfirmedLabel }[] = [
  {
    name: "Masala Instant Noodles",
    tag: "High sodium",
    label: {
      product_name: "Masala Instant Noodles (Sample)",
      brand: "Example Pack",
      barcode: "8901058851298",
      serving_size_g: 70,
      ingredients_text:
        "Refined wheat flour (maida), palm oil, iodized salt, spices, sugar, acidity regulators, flavour enhancer (INS 621), potassium chloride (INS 508)",
      allergen_declaration_text: "Contains wheat (gluten)",
      source: "manual",
      nutrition_per_100g: {
        energy_kcal: 425,
        sodium_mg: 1120,
        added_sugar_g: 2.5,
        total_sugar_g: 3.0,
        saturated_fat_g: 7.8,
        trans_fat_g: 0.1,
        potassium_mg: 420,
        phosphorus_mg: 180,
        protein_g: 8.2,
        fiber_g: 3.0,
        gluten_ppm: null,
      },
    },
  },
  {
    name: "Til-Sarson Pickle",
    tag: "FSSAI blind spots",
    label: {
      product_name: "Regional Pickle Mix (Sample)",
      brand: "Example Pack",
      serving_size_g: 20,
      ingredients_text: "Raw mango, sarson oil, til seeds, salt, red chilli powder, turmeric, fenugreek, sodium benzoate (INS 211)",
      allergen_declaration_text: "None declared on front",
      source: "manual",
      nutrition_per_100g: {
        energy_kcal: 210,
        sodium_mg: 1950,
        added_sugar_g: 0,
        total_sugar_g: 1.5,
        saturated_fat_g: 2.0,
        trans_fat_g: 0,
        potassium_mg: 220,
        phosphorus_mg: 65,
        protein_g: 2.4,
        fiber_g: 3.2,
        gluten_ppm: null,
      },
    },
  },
  {
    name: "Zero-Sugar Fizzy Drink",
    tag: "INS 951 / 338",
    label: {
      product_name: "Zero-Sugar Cola (Sample)",
      brand: "Example Pack",
      serving_size_g: 300,
      ingredients_text: "Carbonated water, caramel colour, phosphoric acid (INS 338), aspartame (INS 951), acesulfame potassium (INS 950), sodium benzoate (INS 211)",
      allergen_declaration_text: "Contains phenylalanine source",
      source: "manual",
      nutrition_per_100g: {
        energy_kcal: 0.5,
        sodium_mg: 12,
        added_sugar_g: 0,
        total_sugar_g: 0,
        saturated_fat_g: 0,
        trans_fat_g: 0,
        potassium_mg: 15,
        phosphorus_mg: 17,
        protein_g: 0,
        fiber_g: 0,
        gluten_ppm: null,
      },
    },
  },
  {
    name: "Roasted Chickpea & Oat Mix",
    tag: "Balanced snack",
    label: {
      product_name: "Roasted Chana & Oat Mix (Sample)",
      brand: "Example Pack",
      serving_size_g: 30,
      ingredients_text: "Roasted chickpeas, rolled oats, olive oil, cumin, black pepper, light sea salt",
      allergen_declaration_text: "May contain traces of tree nuts",
      source: "manual",
      nutrition_per_100g: {
        energy_kcal: 365,
        sodium_mg: 190,
        added_sugar_g: 0,
        total_sugar_g: 3.5,
        saturated_fat_g: 1.2,
        trans_fat_g: 0,
        potassium_mg: 480,
        phosphorus_mg: 240,
        protein_g: 16.0,
        fiber_g: 9.5,
        gluten_ppm: null,
      },
    },
  },
];

export const EMPTY_LABEL: ConfirmedLabel = {
  product_name: "",
  brand: "",
  barcode: "",
  serving_size_g: 30,
  ingredients_text: "",
  allergen_declaration_text: "",
  source: "manual",
  nutrition_per_100g: {
    energy_kcal: null,
    sodium_mg: null,
    added_sugar_g: null,
    total_sugar_g: null,
    saturated_fat_g: null,
    trans_fat_g: null,
    potassium_mg: null,
    phosphorus_mg: null,
    protein_g: null,
    fiber_g: null,
    gluten_ppm: null,
  },
};
