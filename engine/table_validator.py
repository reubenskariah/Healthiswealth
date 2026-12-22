"""Deterministic nutrition table sanity validator.

Checks:
- Per-100g values <= 100 g for mass nutrients
- Salt-to-sodium consistency (sodium_mg ~ salt_g * 400; derives sodium if missing with derived=True)
- saturated_fat + trans_fat <= total_fat
- added_sugar <= total_sugar
- Macro-to-kcal consistency (4*carbs + 4*protein + 9*fat + 2*fiber vs declared energy_kcal)

Never invents unprinted values: unprinted cells remain null (never 0). Any computed
value is explicitly flagged with derived=True.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class ValidationIssue(BaseModel):
    field: str
    severity: str  # "error" | "needs_review" | "info"
    message: str


class ExtractedNutrientCell(BaseModel):
    key: str
    label: str
    value_per_100g: Optional[float] = None
    value_per_serving: Optional[float] = None
    unit: str
    derived: bool = False
    confidence: Optional[float] = None
    needs_review: bool = False
    review_reason: Optional[str] = None


class TableValidationResult(BaseModel):
    valid: bool
    needs_review: bool
    issues: list[ValidationIssue] = Field(default_factory=list)
    derived_fields: list[str] = Field(default_factory=list)
    computed_kcal: Optional[float] = None


def validate_nutrition_cells(
    *,
    energy_kcal: Optional[float] = None,
    protein_g: Optional[float] = None,
    carbs_g: Optional[float] = None,
    total_sugar_g: Optional[float] = None,
    added_sugar_g: Optional[float] = None,
    total_fat_g: Optional[float] = None,
    saturated_fat_g: Optional[float] = None,
    trans_fat_g: Optional[float] = None,
    fiber_g: Optional[float] = None,
    sodium_mg: Optional[float] = None,
    salt_g: Optional[float] = None,
    potassium_mg: Optional[float] = None,
    phosphorus_mg: Optional[float] = None,
) -> tuple[TableValidationResult, dict[str, Optional[float]]]:
    """Validate nutrition values per 100 g and optionally derive sodium from salt."""
    issues: list[ValidationIssue] = []
    derived_fields: list[str] = []

    values: dict[str, Optional[float]] = {
        "energy_kcal": energy_kcal,
        "protein_g": protein_g,
        "carbs_g": carbs_g,
        "total_sugar_g": total_sugar_g,
        "added_sugar_g": added_sugar_g,
        "total_fat_g": total_fat_g,
        "saturated_fat_g": saturated_fat_g,
        "trans_fat_g": trans_fat_g,
        "fiber_g": fiber_g,
        "sodium_mg": sodium_mg,
        "salt_g": salt_g,
        "potassium_mg": potassium_mg,
        "phosphorus_mg": phosphorus_mg,
    }

    # 1. Mass nutrients <= 100 g per 100 g
    mass_keys = (
        "protein_g",
        "carbs_g",
        "total_sugar_g",
        "added_sugar_g",
        "total_fat_g",
        "saturated_fat_g",
        "trans_fat_g",
        "fiber_g",
        "salt_g",
    )
    for key in mass_keys:
        val = values[key]
        if val is not None and val < 0:
            issues.append(ValidationIssue(field=key, severity="needs_review", message=f"{key} cannot be negative ({val})."))
        elif val is not None and val > 100.0:
            issues.append(
                ValidationIssue(
                    field=key,
                    severity="needs_review",
                    message=f"{key} is {val:.1f} g per 100 g, exceeding physical 100 g cap.",
                )
            )

    # 2. Sum of main macronutrients sanity (protein + carbs + fat <= 105 g allowing rounding)
    macro_vals = [v for v in (protein_g, carbs_g, total_fat_g) if v is not None]
    if len(macro_vals) == 3 and sum(macro_vals) > 105.0:
        issues.append(
            ValidationIssue(
                field="macros",
                severity="needs_review",
                message=f"Protein + carbs + fat sums to {sum(macro_vals):.1f} g (>105 g per 100 g). Verify OCR column.",
            )
        )

    # 3. Salt-to-sodium derivation & consistency check (1 g salt ~= 400 mg sodium)
    if sodium_mg is None and salt_g is not None:
        values["sodium_mg"] = round(salt_g * 400.0, 1)
        derived_fields.append("sodium_mg")
        issues.append(
            ValidationIssue(
                field="sodium_mg",
                severity="info",
                message=f"Derived sodium ({values['sodium_mg']:.1f} mg) from declared salt ({salt_g:.2f} g * 400).",
            )
        )
    elif sodium_mg is not None and salt_g is not None:
        expected_na = salt_g * 400.0
        diff_pct = abs(sodium_mg - expected_na) / max(expected_na, 1.0)
        if diff_pct > 0.25 and abs(sodium_mg - expected_na) > 50.0:
            issues.append(
                ValidationIssue(
                    field="sodium_mg",
                    severity="needs_review",
                    message=(
                        f"Declared sodium ({sodium_mg:.0f} mg) differs from salt*400 "
                        f"({expected_na:.0f} mg). Check whether sodium is printed per serving."
                    ),
                )
            )

    # 4. Saturated + trans fat <= total fat
    if total_fat_g is not None and (saturated_fat_g is not None or trans_fat_g is not None):
        sub_fat = (saturated_fat_g or 0.0) + (trans_fat_g or 0.0)
        if sub_fat > total_fat_g + 0.5:
            issues.append(
                ValidationIssue(
                    field="saturated_fat_g",
                    severity="needs_review",
                    message=(
                        f"Saturated ({saturated_fat_g or 0:.1f} g) + trans ({trans_fat_g or 0:.1f} g) "
                        f"exceeds total fat ({total_fat_g:.1f} g)."
                    ),
                )
            )

    # 5. Added sugar <= total sugar
    if total_sugar_g is not None and added_sugar_g is not None:
        if added_sugar_g > total_sugar_g + 0.5:
            issues.append(
                ValidationIssue(
                    field="added_sugar_g",
                    severity="needs_review",
                    message=(
                        f"Added sugar ({added_sugar_g:.1f} g) exceeds total sugar "
                        f"({total_sugar_g:.1f} g). Check OCR alignment."
                    ),
                )
            )

    # 6. Macro-to-kcal consistency (Atwater factors: 4/4/9 + 2 for fiber)
    computed_kcal: Optional[float] = None
    if all(x is not None for x in (protein_g, carbs_g, total_fat_g)):
        computed_kcal = round(
            (protein_g or 0.0) * 4.0
            + (carbs_g or 0.0) * 4.0
            + (total_fat_g or 0.0) * 9.0
            + (fiber_g or 0.0) * 2.0,
            1,
        )
        if energy_kcal is not None:
            delta = abs(energy_kcal - computed_kcal)
            rel = delta / max(computed_kcal, 1.0)
            if delta > 35.0 and rel > 0.20:
                issues.append(
                    ValidationIssue(
                        field="energy_kcal",
                        severity="needs_review",
                        message=(
                            f"Declared energy ({energy_kcal:.0f} kcal) differs from Atwater macro estimate "
                            f"({computed_kcal:.0f} kcal). Verify per-100g vs per-serving values."
                        ),
                    )
                )

    needs_review = any(i.severity in {"error", "needs_review"} for i in issues)
    return (
        TableValidationResult(
            valid=not any(i.severity == "error" for i in issues),
            needs_review=needs_review,
            issues=issues,
            derived_fields=derived_fields,
            computed_kcal=computed_kcal,
        ),
        values,
    )
