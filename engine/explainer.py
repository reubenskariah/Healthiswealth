"""Structured explanation builder grounded strictly in deterministic rule outputs.

Never invents mg, ppm, ADI, or percentage values. Every explanation links directly
to a verified source_ref from data/manifest.jsonl.
"""

from __future__ import annotations

from engine.models import (
    AdditiveFlag,
    HardGate,
    NutrientFlag,
    StructuredExplanation,
)


def build_explanations(
    hard_gates: list[HardGate],
    nutrient_flags: list[NutrientFlag],
    additive_flags: list[AdditiveFlag],
) -> list[StructuredExplanation]:
    items: list[StructuredExplanation] = []

    for gate in hard_gates:
        items.append(
            StructuredExplanation(
                factor=gate.title,
                measured_value=", ".join(gate.matched_terms) or "present",
                user_limit="0 exposure (hard gate)" if gate.severity == "avoid" else "limit / monitor",
                remaining_budget_pct=0.0 if gate.severity == "avoid" else None,
                source_ref=", ".join(gate.source_ids),
                explanation=gate.reason,
            )
        )

    for nf in nutrient_flags:
        if nf.status == "missing":
            items.append(
                StructuredExplanation(
                    factor=nf.label,
                    measured_value="Not printed on pack",
                    user_limit=f"{nf.daily_budget:.0f} {nf.unit}/day",
                    remaining_budget_pct=None,
                    source_ref=nf.source_id,
                    explanation="Value omitted from packet label; check the physical pack before assuming zero.",
                )
            )
            continue

        remaining = None
        if nf.direction == "limit_max" and nf.pct_budget_high is not None:
            remaining = round(max(0.0, 100.0 - nf.pct_budget_high), 1)

        if nf.status in {"high", "caution"} or nf.direction == "limit_max":
            items.append(
                StructuredExplanation(
                    factor=nf.label,
                    measured_value=(
                        f"{nf.per_serving_point:.1f} {nf.unit} "
                        f"(range {nf.per_serving_low:.1f}-{nf.per_serving_high:.1f} {nf.unit})"
                    ),
                    user_limit=f"{nf.daily_budget:.0f} {nf.unit}/day",
                    remaining_budget_pct=remaining,
                    source_ref=nf.source_id,
                    explanation=(
                        f"Uses {nf.pct_budget_low:.0f}% to {nf.pct_budget_high:.0f}% of your daily "
                        f"{nf.label.lower()} budget per serving under 0.90x to 1.20x tolerance bounds."
                    ),
                )
            )

    for add in additive_flags:
        if add.severity in {"caution", "avoid"}:
            adi_txt = (
                f"{add.adi_mg_per_day_for_user:.1f} mg/day"
                if add.adi_mg_per_day_for_user is not None
                else "No ADI established / restricted"
            )
            measured = (
                f"<= {add.estimated_weight_pct_high:.1f}% (rank #{add.ingredient_rank})"
                if add.estimated_weight_pct_high is not None
                else "Undisclosed %"
            )
            items.append(
                StructuredExplanation(
                    factor=f"{add.name} ({add.ins_code})",
                    measured_value=measured,
                    user_limit=adi_txt,
                    remaining_budget_pct=None,
                    source_ref=", ".join(add.source_ids),
                    explanation=f"{add.note} {add.uncertainty_note}",
                )
            )

    return items
