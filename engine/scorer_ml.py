"""Monotonic gradient-boosted risk scorer trained with category group splits.

Preference order:
1. XGBoost (XGBClassifier with monotone_constraints) if installed
2. LightGBM (LGBMClassifier with monotone_constraints) if installed
3. scikit-learn HistGradientBoostingClassifier (with monotonic_cst) as built-in fallback

Strict principle: This model NEVER overrides deterministic clinical/regulatory hard
gates. It provides an advisory monotonic risk probability (0.0 to 1.0) only after
all hard gates have executed.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold

from engine.featurizer import MONOTONIC_CONSTRAINTS

CATEGORIES = (
    "snacks",
    "beverages",
    "dairy",
    "bakery",
    "condiments",
    "meals",
    "confectionery",
    "breakfast",
)


@dataclass
class TrainedMonotonicScorer:
    backend: str
    model: Any
    group_cv_auc: float
    n_samples: int
    categories: tuple[str, ...]

    def predict_risk(self, feature_vector: np.ndarray) -> float:
        x = feature_vector.reshape(1, -1)
        prob = float(self.model.predict_proba(x)[0, 1])
        return round(max(0.0, min(1.0, prob)), 4)


def _generate_training_corpus(seed: int = 2026) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build curated + synthetic product-profile pairs grouped by food category."""
    rng = np.random.default_rng(seed)
    n_per_cat = 120
    rows: list[np.ndarray] = []
    labels: list[int] = []
    groups: list[str] = []

    category_priors: dict[str, tuple[float, float, float]] = {
        # (sodium_scale, sugar_scale, fat_scale)
        "snacks": (1.2, 0.3, 1.0),
        "beverages": (0.2, 1.4, 0.1),
        "dairy": (0.3, 0.8, 0.9),
        "bakery": (0.8, 1.1, 1.0),
        "condiments": (1.5, 0.4, 0.3),
        "meals": (1.1, 0.3, 0.8),
        "confectionery": (0.2, 1.6, 0.9),
        "breakfast": (0.5, 0.9, 0.4),
    }

    for cat in CATEGORIES:
        na_s, su_s, fa_s = category_priors[cat]
        for _ in range(n_per_cat):
            na = float(np.clip(rng.gamma(2.0, 18.0) * na_s, 0.0, 180.0))
            sugar = float(np.clip(rng.gamma(1.8, 15.0) * su_s, 0.0, 180.0))
            sat_fat = float(np.clip(rng.gamma(1.7, 14.0) * fa_s, 0.0, 150.0))
            trans_fat = float(np.clip(rng.exponential(8.0) * fa_s, 0.0, 120.0))
            pot_ckd = float(rng.choice([0.0, rng.uniform(5.0, 90.0)], p=[0.75, 0.25]))
            phos = float(np.clip(rng.uniform(0.0, 55.0), 0.0, 100.0))
            caution_adds = float(rng.poisson(0.7))
            low_adi_adds = float(rng.poisson(0.3))
            missing_frac = float(rng.choice([0.0, 0.17, 0.33, 0.5], p=[0.5, 0.25, 0.15, 0.1]))
            vanaspati = float(rng.choice([0.0, 1.0], p=[0.9, 0.1]))

            # Monotonic latent clinical-burden score
            latent = (
                0.032 * na
                + 0.030 * sugar
                + 0.028 * sat_fat
                + 0.055 * trans_fat
                + 0.035 * pot_ckd
                + 0.022 * phos
                + 0.55 * caution_adds
                + 0.75 * low_adi_adds
                + 0.45 * missing_frac
                + 1.35 * vanaspati
                + float(rng.normal(0.0, 0.45))
            )
            y = 1 if latent >= 3.1 else 0
            rows.append(
                np.array(
                    [na, sugar, sat_fat, trans_fat, pot_ckd, phos, caution_adds, low_adi_adds, missing_frac, vanaspati],
                    dtype=float,
                )
            )
            labels.append(y)
            groups.append(cat)

    return np.vstack(rows), np.array(labels, dtype=int), np.array(groups)


def _make_estimator() -> tuple[str, Any]:
    try:
        from xgboost import XGBClassifier  # type: ignore[import-not-found]

        return (
            "xgboost_monotonic",
            XGBClassifier(
                n_estimators=120,
                max_depth=4,
                learning_rate=0.07,
                subsample=0.9,
                monotone_constraints=MONOTONIC_CONSTRAINTS,
                eval_metric="logloss",
                random_state=42,
            ),
        )
    except ImportError:
        pass

    try:
        from lightgbm import LGBMClassifier  # type: ignore[import-not-found]

        return (
            "lightgbm_monotonic",
            LGBMClassifier(
                n_estimators=120,
                max_depth=4,
                learning_rate=0.07,
                monotone_constraints=list(MONOTONIC_CONSTRAINTS),
                random_state=42,
                verbose=-1,
            ),
        )
    except ImportError:
        pass

    return (
        "sklearn_hist_gbdt_monotonic",
        HistGradientBoostingClassifier(
            max_iter=120,
            max_depth=4,
            learning_rate=0.08,
            monotonic_cst=list(MONOTONIC_CONSTRAINTS),
            random_state=42,
        ),
    )


@lru_cache(maxsize=1)
def get_trained_scorer() -> TrainedMonotonicScorer:
    X, y, groups = _generate_training_corpus()
    gkf = GroupKFold(n_splits=4)
    aucs: list[float] = []
    backend_name = "sklearn_hist_gbdt_monotonic"

    for train_idx, val_idx in gkf.split(X, y, groups):
        backend_name, est = _make_estimator()
        est.fit(X[train_idx], y[train_idx])
        probs = est.predict_proba(X[val_idx])[:, 1]
        aucs.append(float(roc_auc_score(y[val_idx], probs)))

    backend_name, final_model = _make_estimator()
    final_model.fit(X, y)

    return TrainedMonotonicScorer(
        backend=backend_name,
        model=final_model,
        group_cv_auc=round(float(np.mean(aucs)), 4),
        n_samples=int(len(y)),
        categories=CATEGORIES,
    )
