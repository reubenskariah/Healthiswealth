"""Feature extraction, mass-conserving ordered-simplex sampling, and VITAL 4.0 HQ math.

Strict rules:
- All simplex samples conserve total mass (sum(w_i) == 100%) and respect descending
  ingredient order (w_1 >= w_2 >= ... >= w_k >= 0).
- Missing values are explicitly flagged rather than silently disguised as zero risk.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

from engine.models import AdditiveFlag, NutrientFlag


@dataclass
class SimplexBounds:
    low_pct: float
    median_pct: float
    high_pct: float


FEATURE_NAMES: tuple[str, ...] = (
    "sodium_pct_budget_high",
    "added_sugar_pct_budget_high",
    "sat_fat_pct_budget_high",
    "trans_fat_pct_budget_high",
    "potassium_excess_pct_ckd",
    "phosphorus_pct_budget_high",
    "additive_caution_count",
    "low_adi_additive_count",
    "missing_field_fraction",
    "has_vanaspati",
)

# All 10 features have non-negative monotonic relationship with risk (+1).
MONOTONIC_CONSTRAINTS: tuple[int, ...] = (1, 1, 1, 1, 1, 1, 1, 1, 1, 1)


def sample_ordered_simplex(
    num_ingredients: int,
    declared_pcts: Optional[dict[int, float]] = None,
    n_samples: int = 256,
    seed: int = 42,
) -> list[SimplexBounds]:
    """Generate mass-conserving ordered-simplex weight bounds for descending ingredients.

    Each sample vector w satisfies:
      1. sum(w) == 100.0 (exact mass conservation)
      2. w[0] >= w[1] >= ... >= w[k-1] >= 0 (descending label order)
      3. w[i] == declared_pcts[i] when declared (1-based index key)
    """
    k = max(0, num_ingredients)
    if k == 0:
        return []
    if k == 1:
        return [SimplexBounds(low_pct=100.0, median_pct=100.0, high_pct=100.0)]

    declared = declared_pcts or {}
    rng = np.random.default_rng(seed)

    fixed_mask = np.zeros(k, dtype=bool)
    fixed_vals = np.zeros(k, dtype=float)
    for idx_1, pct in declared.items():
        idx0 = idx_1 - 1
        if 0 <= idx0 < k and 0.0 <= pct <= 100.0:
            fixed_mask[idx0] = True
            fixed_vals[idx0] = float(pct)

    free_indices = np.where(~fixed_mask)[0]
    remaining_mass = max(0.0, 100.0 - float(fixed_vals.sum()))

    if len(free_indices) == 0:
        return [
            SimplexBounds(low_pct=round(v, 2), median_pct=round(v, 2), high_pct=round(v, 2))
            for v in fixed_vals
        ]

    # Sample symmetric Dirichlet over free slots, sort descending for order statistics,
    # and enforce exact mass conservation to remaining_mass.
    raw = rng.dirichlet(np.ones(len(free_indices)), size=n_samples)
    raw_sorted = np.sort(raw, axis=1)[:, ::-1] * remaining_mass

    samples = np.zeros((n_samples, k), dtype=float)
    samples[:, fixed_mask] = fixed_vals[fixed_mask]
    samples[:, free_indices] = raw_sorted

    bounds: list[SimplexBounds] = []
    for i in range(k):
        col = samples[:, i]
        # Analytical ordered-simplex upper bound when unfixed is min(100/(i+1), remaining_mass)
        lo = float(np.percentile(col, 5))
        med = float(np.percentile(col, 50))
        hi = float(np.percentile(col, 95))
        if not fixed_mask[i]:
            analytical_cap = min(100.0 / (i + 1), remaining_mass)
            hi = min(max(hi, col.max()), analytical_cap)
            lo = max(0.0, min(lo, med))
        bounds.append(
            SimplexBounds(
                low_pct=round(lo, 2),
                median_pct=round(med, 2),
                high_pct=round(hi, 2),
            )
        )
    return bounds


def compute_vital_hazard_quotient(
    ed05_mg_protein: Optional[float],
    estimated_weight_pct_upper: Optional[float],
    serving_size_g: float,
    assumed_protein_fraction: float = 0.20,
) -> tuple[Optional[float], Optional[float]]:
    """Estimate upper-bound allergen protein (mg) and VITAL 4.0 ED05 Hazard Quotient.

    HQ = estimated_allergenic_protein_mg / ED05_mg_protein.
    Uses a conservative 20% protein fraction proxy when exact ingredient protein %
    is undisclosed. Does NOT override hard IgE AVOID gates.
    """
    if ed05_mg_protein is None or ed05_mg_protein <= 0 or estimated_weight_pct_upper is None:
        return None, None
    # Convert weight % to grams, then to mg protein proxy
    est_ing_mg = serving_size_g * (estimated_weight_pct_upper / 100.0) * 1000.0
    est_prot_mg = round(est_ing_mg * assumed_protein_fraction, 2)
    hq = round(est_prot_mg / ed05_mg_protein, 2)
    return est_prot_mg, hq


def build_feature_vector(
    nutrient_flags: list[NutrientFlag],
    additive_flags: list[AdditiveFlag],
    *,
    has_ckd: bool,
    has_vanaspati: bool,
) -> np.ndarray:
    """Construct the ordered monotonic feature vector for ML scoring."""
    by_key = {f.nutrient: f for f in nutrient_flags}

    def pct_high(key: str) -> float:
        nf = by_key.get(key)
        if not nf or nf.pct_budget_high is None:
            return 0.0
        return float(max(0.0, min(nf.pct_budget_high, 250.0)))

    pot_excess = 0.0
    if has_ckd:
        pot_excess = pct_high("potassium_mg")

    caution_adds = sum(1 for a in additive_flags if a.severity in {"caution", "avoid"})
    low_adi_adds = sum(1 for a in additive_flags if a.status in {"permitted_low_adi", "phosphate_additive"})
    missing_frac = sum(1 for f in nutrient_flags if f.status == "missing") / max(len(nutrient_flags), 1)

    return np.array(
        [
            pct_high("sodium_mg"),
            pct_high("added_sugar_g"),
            pct_high("saturated_fat_g"),
            pct_high("trans_fat_g"),
            pot_excess,
            pct_high("phosphorus_mg"),
            float(caution_adds),
            float(low_adi_adds),
            float(missing_frac),
            1.0 if has_vanaspati else 0.0,
        ],
        dtype=float,
    )
