"""Pydantic models for Healthiswealth API requests and deterministic responses."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

Sex = Literal["male", "female", "other"]
Verdict = Literal["OK_IN_MODERATION", "CAUTION_LIMIT", "AVOID"]


class UserProfile(BaseModel):
    age: Optional[int] = Field(default=30, ge=1, le=120)
    weight_kg: Optional[float] = Field(default=None, gt=5, le=350)
    sex: Sex = "male"
    pregnant: bool = False
    conditions: list[str] = Field(default_factory=list)
    allergies: list[str] = Field(default_factory=list)
    medications: list[str] = Field(default_factory=list)


class NutritionPer100g(BaseModel):
    energy_kcal: Optional[float] = Field(default=None, ge=0)
    sodium_mg: Optional[float] = Field(default=None, ge=0)
    added_sugar_g: Optional[float] = Field(default=None, ge=0)
    total_sugar_g: Optional[float] = Field(default=None, ge=0)
    saturated_fat_g: Optional[float] = Field(default=None, ge=0)
    trans_fat_g: Optional[float] = Field(default=None, ge=0)
    potassium_mg: Optional[float] = Field(default=None, ge=0)
    phosphorus_mg: Optional[float] = Field(default=None, ge=0)
    protein_g: Optional[float] = Field(default=None, ge=0)
    fiber_g: Optional[float] = Field(default=None, ge=0)
    gluten_ppm: Optional[float] = Field(default=None, ge=0)


class ConfirmedLabel(BaseModel):
    product_name: str = "Scanned Food Product"
    brand: Optional[str] = None
    barcode: Optional[str] = None
    serving_size_g: float = Field(default=30.0, gt=0, le=2000)
    ingredients_text: str = ""
    allergen_declaration_text: str = ""
    nutrition_per_100g: NutritionPer100g = Field(default_factory=NutritionPer100g)
    source: Literal["barcode", "ocr", "manual"] = "manual"
    explicit_additive_ppm: dict[str, float] = Field(default_factory=dict)


class AnalyzeRequest(BaseModel):
    profile: UserProfile
    label: ConfirmedLabel


class HardGate(BaseModel):
    code: str
    category: Literal["allergen", "metabolic", "celiac", "ban", "interaction"]
    severity: Literal["avoid", "caution"]
    title: str
    matched_terms: list[str]
    reason: str
    fssai_blind_spot_warning: Optional[str] = None
    source_ids: list[str]


class NutrientFlag(BaseModel):
    nutrient: str
    label: str
    status: Literal["ok", "caution", "high", "missing"]
    per_100g: Optional[float] = None
    per_serving_point: Optional[float] = None
    per_serving_low: Optional[float] = None
    per_serving_high: Optional[float] = None
    unit: str
    daily_budget: float
    direction: Literal["limit_max", "target_min"] = "limit_max"
    pct_budget_point: Optional[float] = None
    pct_budget_low: Optional[float] = None
    pct_budget_high: Optional[float] = None
    tolerance_note: str
    source_id: str


class AdditiveFlag(BaseModel):
    ins_code: str
    e_code: str
    name: str
    function: str
    status: str
    severity: Literal["info", "caution", "avoid"]
    ingredient_rank: Optional[int] = None
    estimated_weight_pct_low: Optional[float] = None
    estimated_weight_pct_high: Optional[float] = None
    adi_mg_per_kg_bw: Optional[float] = None
    adi_mg_per_day_for_user: Optional[float] = None
    estimated_mg_per_serving_upper: Optional[float] = None
    pct_adi_upper: Optional[float] = None
    exact_ppm_provided: bool = False
    uncertainty_note: str
    note: str
    source_ids: list[str]


class SafePortion(BaseModel):
    max_grams: float
    max_servings: float
    daily_max_grams: float
    limiting_factor: str
    basis_note: str


class EvidenceCitation(BaseModel):
    id: str
    title: str
    agency_or_journal: str
    year: int
    jurisdiction: str
    url: str
    doi: Optional[str] = None
    pmid: Optional[str] = None
    key_thresholds: str
    notes: str


class AnalysisResponse(BaseModel):
    verdict: Verdict
    headline: str
    summary_reasons: list[str]
    weight_used_kg: float
    weight_fallback_used: bool
    weight_fallback_note: Optional[str] = None
    tolerance_summary: str
    hard_gates: list[HardGate]
    nutrient_flags: list[NutrientFlag]
    additive_flags: list[AdditiveFlag]
    safe_portion: Optional[SafePortion] = None
    celiac_exposure_mg_per_serving: Optional[float] = None
    precedence_notes: list[str]
    evidence: list[EvidenceCitation]
    non_diagnostic_notice: str
    rules_version: str


class BarcodeLookupResponse(BaseModel):
    found: bool
    barcode: str
    label: Optional[ConfirmedLabel] = None
    message: str
    data_source: str = "Open Food Facts"


class OcrExtractResponse(BaseModel):
    backend_used: str
    raw_text: str
    label: ConfirmedLabel
    warnings: list[str]
