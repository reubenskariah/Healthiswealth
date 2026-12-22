export type Sex = "male" | "female" | "other";
export type Verdict = "OK_IN_MODERATION" | "CAUTION_LIMIT" | "AVOID";

export interface UserProfile {
  age: number | null;
  weight_kg: number | null;
  sex: Sex;
  pregnant: boolean;
  conditions: string[];
  allergies: string[];
  medications: string[];
}

export interface NutritionPer100g {
  energy_kcal: number | null;
  sodium_mg: number | null;
  added_sugar_g: number | null;
  total_sugar_g: number | null;
  saturated_fat_g: number | null;
  trans_fat_g: number | null;
  potassium_mg: number | null;
  phosphorus_mg: number | null;
  protein_g: number | null;
  fiber_g: number | null;
  gluten_ppm: number | null;
}

export interface ConfirmedLabel {
  product_name: string;
  brand?: string | null;
  barcode?: string | null;
  food_category?: string | null;
  serving_size_g: number;
  ingredients_text: string;
  allergen_declaration_text: string;
  nutrition_per_100g: NutritionPer100g;
  source: "barcode" | "ocr" | "manual";
  explicit_additive_ppm?: Record<string, number>;
}

export interface HardGate {
  code: string;
  category: "allergen" | "metabolic" | "celiac" | "ban" | "interaction" | "trans_fat";
  severity: "avoid" | "caution";
  title: string;
  matched_terms: string[];
  reason: string;
  fssai_blind_spot_warning?: string | null;
  source_ids: string[];
}

export interface NutrientFlag {
  nutrient: string;
  label: string;
  status: "ok" | "caution" | "high" | "missing";
  per_100g: number | null;
  per_serving_point: number | null;
  per_serving_low: number | null;
  per_serving_high: number | null;
  unit: string;
  daily_budget: number;
  direction: "limit_max" | "target_min";
  pct_budget_point: number | null;
  pct_budget_low: number | null;
  pct_budget_high: number | null;
  tolerance_note: string;
  source_id: string;
}

export interface AdditiveFlag {
  ins_code: string;
  e_code: string;
  name: string;
  function: string;
  status: string;
  severity: "info" | "caution" | "avoid";
  ingredient_rank: number | null;
  nesting_depth?: number;
  estimated_weight_pct_low: number | null;
  estimated_weight_pct_median?: number | null;
  estimated_weight_pct_high: number | null;
  adi_mg_per_kg_bw: number | null;
  adi_mg_per_day_for_user: number | null;
  estimated_mg_per_serving_upper: number | null;
  pct_adi_upper: number | null;
  exact_ppm_provided: boolean;
  uncertainty_note: string;
  note: string;
  source_ids: string[];
}

export interface AllergenHazardQuotient {
  allergen: string;
  ed05_mg_protein: number | null;
  estimated_mg_protein_upper: number | null;
  hazard_quotient: number | null;
  note: string;
  source_ids: string[];
}

export interface StructuredExplanation {
  factor: string;
  measured_value: string;
  user_limit: string;
  remaining_budget_pct: number | null;
  source_ref: string;
  explanation: string;
}

export interface SafePortion {
  max_grams: number;
  max_servings: number;
  daily_max_grams: number;
  limiting_factor: string;
  basis_note: string;
}

export interface EvidenceCitation {
  id: string;
  title: string;
  agency_or_journal: string;
  year: number;
  jurisdiction: string;
  url: string;
  doi?: string | null;
  pmid?: string | null;
  key_thresholds: string;
  notes: string;
}

export interface AnalysisResponse {
  verdict: Verdict;
  headline: string;
  summary_reasons: string[];
  weight_used_kg: number;
  weight_fallback_used: boolean;
  weight_fallback_note?: string | null;
  tolerance_summary: string;
  jurisdiction_tolerance_source: string;
  hard_gates: HardGate[];
  nutrient_flags: NutrientFlag[];
  additive_flags: AdditiveFlag[];
  allergen_hazard_quotients: AllergenHazardQuotient[];
  explanations: StructuredExplanation[];
  safe_portion: SafePortion | null;
  celiac_exposure_mg_per_serving: number | null;
  ml_risk_score: number | null;
  ml_risk_band: "low" | "moderate" | "high" | "blocked" | null;
  ml_model_backend: string | null;
  parsed_ingredient_count: number;
  precedence_notes: string[];
  evidence: EvidenceCitation[];
  non_diagnostic_notice: string;
  rules_version: string;
}

export interface BarcodeLookupResponse {
  found: boolean;
  barcode: string;
  label: ConfirmedLabel | null;
  message: string;
  data_source: string;
  cache_hit: boolean;
  fallback_to_ocr: boolean;
}

export interface ExtractedNutrientCell {
  key: string;
  label: string;
  value_per_100g: number | null;
  value_per_serving: number | null;
  unit: string;
  derived: boolean;
  confidence?: number | null;
  needs_review: boolean;
  review_reason: string | null;
}

export interface TableValidationIssue {
  field: string;
  severity: string;
  message: string;
}

export interface TableExtractResponse {
  backend_used: string;
  extraction_source: string;
  table_detected: boolean;
  bbox: { x: number; y: number; width: number; height: number } | null;
  serving_size_g: number | null;
  columns_present: string[];
  nutrients: ExtractedNutrientCell[];
  ingredients_text: string;
  allergen_statement: string;
  legibility_notes: string[];
  validation: {
    valid: boolean;
    needs_review: boolean;
    issues: TableValidationIssue[];
    derived_fields: string[];
    computed_kcal: number | null;
  };
  raw_text: string;
}

export interface BasketItem {
  label: ConfirmedLabel;
  grams: number;
}

export interface BasketNutrientTotal {
  nutrient: string;
  label: string;
  unit: string;
  total_point: number;
  total_low: number;
  total_high: number;
  daily_budget: number;
  pct_budget_low: number;
  pct_budget_high: number;
  status: "ok" | "caution" | "high";
  direction: "limit_max" | "target_min";
}

export interface BasketSwapSuggestion {
  product_name: string;
  limiting_nutrient: string;
  suggestion: string;
}

export interface BasketAnalyzeResponse {
  overall_verdict: Verdict;
  item_count: number;
  hard_gates: HardGate[];
  nutrient_totals: BasketNutrientTotal[];
  swap_suggestions: BasketSwapSuggestion[];
  non_diagnostic_notice: string;
  rules_version: string;
}

export interface ScanHistoryEntry {
  id: string;
  scanned_at: string;
  label: ConfirmedLabel;
  result: AnalysisResponse;
}
