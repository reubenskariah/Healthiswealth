"""Deterministic clinical and regulatory rules engine for Healthiswealth.

Strict separation: this module contains zero LLM calls. All gates, tolerances,
ordered-simplex bounds, safe portions, and citations derive deterministically
from data/rules_db.json and data/manifest.jsonl.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from engine.data_loader import load_manifest_index, load_rules_db
from engine.models import (
    AdditiveFlag,
    AnalysisResponse,
    ConfirmedLabel,
    EvidenceCitation,
    HardGate,
    NutrientFlag,
    SafePortion,
    UserProfile,
    Verdict,
)


def _normalize_tag(value: str) -> str:
    return re.sub(r"[\s\-]+", "_", value.strip().lower())


def _split_ingredients(text: str) -> list[str]:
    """Split an ingredient statement on top-level commas/semicolons."""
    if not text or not text.strip():
        return []
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text:
        if ch in "([{":
            depth += 1
            buf.append(ch)
        elif ch in ")]}":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch in ",;" and depth == 0:
            item = "".join(buf).strip()
            if item:
                parts.append(item)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _contains_term(haystack: str, term: str) -> bool:
    """Word-boundary case-insensitive search preventing false substrings (til vs lentil, rai vs grain)."""
    escaped = re.escape(term.strip().lower())
    pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
    if term.strip().lower() == "egg":
        # Avoid matching eggplant / brinjal
        pattern = r"(?<![a-z0-9])egg(?!plant)(?![a-z0-9])"
    return re.search(pattern, haystack.lower()) is not None


def _extract_percentage(ingredient_item: str) -> Optional[float]:
    match = re.search(r"(\d+(?:\.\d+)?)\s*%", ingredient_item)
    if not match:
        return None
    val = float(match.group(1))
    return val if 0 < val <= 100 else None


def _resolve_weight(profile: UserProfile, rules: dict[str, Any]) -> tuple[float, bool, Optional[str]]:
    if profile.weight_kg is not None:
        return float(profile.weight_kg), False, None
    ref = rules["reference_weights_kg"]
    fallback_kg = float(ref.get(profile.sex, ref["other"]))
    note = (
        f"Body weight was omitted; ADI calculations use the ICMR-NIN 2020 reference weight "
        f"for adult {profile.sex} ({fallback_kg:.0f} kg). Add your weight in Profile for exact dosing."
    )
    return fallback_kg, True, note


def _has_raas_or_finerenone(medications: list[str], rules: dict[str, Any]) -> list[str]:
    norm_meds = [_normalize_tag(m) for m in medications]
    targets = set(rules["raas_finerenone_meds"])
    matched: list[str] = []
    for raw, norm in zip(medications, norm_meds):
        if norm in targets or any(t in norm for t in ("acei", "ace_inhib", "arb", "finerenone")):
            matched.append(raw)
    return matched


def _detect_additives(
    ingredients_text: str,
    ingredient_items: list[str],
    rules: dict[str, Any],
    weight_kg: float,
    serving_size_g: float,
    explicit_ppm: dict[str, float],
) -> list[AdditiveFlag]:
    """Identify normalized INS/E codes and compute ADI + ordered-simplex bounds."""
    catalog: dict[str, Any] = rules["additives"]
    flags: list[AdditiveFlag] = []
    haystack = ingredients_text.lower()
    total_items = len(ingredient_items)

    # Normalize user/API explicit ppm map keys (allow E951, INS 951, 951)
    norm_ppm: dict[str, float] = {}
    for k, v in explicit_ppm.items():
        clean_k = re.sub(r"[^a-z0-9]", "", k.lower())
        norm_ppm[clean_k] = float(v)

    for ins_code, meta in catalog.items():
        matched = False
        for alias in meta["aliases"]:
            if _contains_term(haystack, alias):
                matched = True
                break
        if not matched:
            continue

        # Locate descending rank (1-based) in ingredient list
        rank: Optional[int] = None
        explicit_pct: Optional[float] = None
        for idx, item in enumerate(ingredient_items, start=1):
            if any(_contains_term(item.lower(), a) for a in meta["aliases"]):
                rank = idx
                explicit_pct = _extract_percentage(item)
                break

        # Ordered-simplex weight interval estimation when % is omitted
        if explicit_pct is not None:
            pct_low = explicit_pct
            pct_high = explicit_pct
            simplex_note = f"Declared at {explicit_pct:.2f}% on label."
        elif rank is not None and total_items > 0:
            pct_low = 0.0
            # For k ingredients in descending order, rank i cannot exceed 100 / i %
            pct_high = round(100.0 / rank, 2)
            simplex_note = (
                f"Exact %/ppm not printed. Ordered-simplex upper bound from ingredient rank #{rank} "
                f"of {total_items} is <= {pct_high:.1f}% by weight (true amount is typically far lower for additives)."
            )
        else:
            pct_low = None
            pct_high = None
            simplex_note = "Exact %/ppm not printed and ingredient rank could not be isolated."

        adi_per_kg = meta.get("adi_mg_per_kg_bw")
        adi_user_day = round(adi_per_kg * weight_kg, 2) if adi_per_kg is not None else None

        # Check explicit ppm
        ins_key = re.sub(r"[^a-z0-9]", "", ins_code.lower())
        e_key = re.sub(r"[^a-z0-9]", "", meta["e_code"].lower())
        num_key = re.sub(r"\D+", "", ins_code)
        ppm_val = norm_ppm.get(ins_key) or norm_ppm.get(e_key) or norm_ppm.get(num_key)

        exact_ppm_provided = ppm_val is not None
        est_mg_upper: Optional[float] = None
        pct_adi_upper: Optional[float] = None

        if ppm_val is not None:
            est_mg_upper = round(ppm_val * serving_size_g / 1000.0, 3)
            simplex_note = f"Using supplied concentration: {ppm_val:.1f} ppm ({est_mg_upper:.2f} mg per {serving_size_g:.0f} g serving)."
            if adi_user_day and adi_user_day > 0:
                pct_adi_upper = round((est_mg_upper / adi_user_day) * 100.0, 1)
        elif pct_high is not None:
            # 1% = 10 mg per g; report pure upper bound transparently without inventing exact dose
            est_mg_upper = round(serving_size_g * (pct_high / 100.0) * 1000.0, 1)
            if adi_user_day and adi_user_day > 0:
                pct_adi_upper = round((est_mg_upper / adi_user_day) * 100.0, 1)

        flags.append(
            AdditiveFlag(
                ins_code=ins_code,
                e_code=meta["e_code"],
                name=meta["name"],
                function=meta["function"],
                status=meta["status"],
                severity=meta["severity"],
                ingredient_rank=rank,
                estimated_weight_pct_low=pct_low,
                estimated_weight_pct_high=pct_high,
                adi_mg_per_kg_bw=adi_per_kg,
                adi_mg_per_day_for_user=adi_user_day,
                estimated_mg_per_serving_upper=est_mg_upper,
                pct_adi_upper=pct_adi_upper,
                exact_ppm_provided=exact_ppm_provided,
                uncertainty_note=simplex_note,
                note=meta.get("ban_note") or meta.get("note", ""),
                source_ids=list(meta.get("source_ids", [])),
            )
        )

    return flags


def _evaluate_hard_gates(
    profile: UserProfile,
    label: ConfirmedLabel,
    additive_flags: list[AdditiveFlag],
    rules: dict[str, Any],
) -> tuple[list[HardGate], Optional[float]]:
    """Run all hard contraindications, bans, and clinical interaction gates first."""
    gates: list[HardGate] = []
    combined_text = f"{label.ingredients_text} {label.allergen_declaration_text}".lower()
    conditions = {_normalize_tag(c) for c in profile.conditions}
    allergies = {_normalize_tag(a) for a in profile.allergies}

    # Normalize allergy input synonyms (e.g., til -> sesame, rai -> mustard, wheat -> gluten)
    allergen_catalog: dict[str, Any] = rules["allergens"]
    expanded_allergies: set[str] = set()
    for user_allergy in allergies:
        if user_allergy in allergen_catalog:
            expanded_allergies.add(user_allergy)
            continue
        matched_key = None
        for key, meta in allergen_catalog.items():
            if _contains_term(user_allergy.replace("_", " "), key.replace("_", " ")) or any(
                _contains_term(user_allergy.replace("_", " "), alias) for alias in meta["aliases"]
            ):
                matched_key = key
                break
        if matched_key:
            expanded_allergies.add(matched_key)

    # 1. IgE Allergens (with Indian regional aliases + FSSAI blind-spot warnings)
    for allergen_key in sorted(expanded_allergies):
        if allergen_key == "gluten" and "celiac" in conditions:
            # Handled explicitly by celiac gate below to include ppm & 10-50 mg tracking
            pass
        meta = allergen_catalog[allergen_key]
        matched_terms = [a for a in meta["aliases"] if _contains_term(combined_text, a)]
        if matched_terms:
            blind_spot_warning = None
            if not meta.get("fssai_mandatory", True):
                blind_spot_warning = (
                    f"FSSAI Blind Spot: {meta['label']} is NOT part of India's 8 mandatory summary allergen "
                    f"declarations (FSSAI Labelling & Display 2020), even though EU Reg. 1169/2011 mandates it. "
                    f"Always read the full ingredient list for regional names."
                )
            gates.append(
                HardGate(
                    code=f"ALLERGEN_{allergen_key.upper()}",
                    category="allergen",
                    severity="avoid",
                    title=f"Allergen detected: {meta['label']}",
                    matched_terms=sorted(set(matched_terms)),
                    reason=(
                        f"Matched declared allergen terms ({', '.join(sorted(set(matched_terms)))}). "
                        f"VITAL 4.0 ED05 reference dose: "
                        f"{meta['vital_4_ed05_mg_protein']} mg protein."
                        if meta.get("vital_4_ed05_mg_protein") is not None
                        else f"Matched declared allergen terms ({', '.join(sorted(set(matched_terms)))})."
                    ),
                    fssai_blind_spot_warning=blind_spot_warning,
                    source_ids=list(meta.get("source_ids", [])),
                )
            )

    # 2. PKU -> Hard AVOID on Aspartame (INS 951)
    if "pku" in conditions or "phenylketonuria" in conditions:
        aspartame_terms = [
            t for t in rules["additives"]["INS 951"]["aliases"] if _contains_term(combined_text, t)
        ]
        if aspartame_terms:
            gates.append(
                HardGate(
                    code="PKU_ASPARTAME",
                    category="metabolic",
                    severity="avoid",
                    title="PKU contraindication: Aspartame (INS 951)",
                    matched_terms=sorted(set(aspartame_terms)),
                    reason=(
                        "Aspartame breaks down to approximately 50% phenylalanine by weight and is strictly "
                        "contraindicated in phenylketonuria (PKU), overriding the JECFA 40 mg/kg ADI."
                    ),
                    source_ids=["PKU-ASPARTAME-PHE", "FSSAI-SWEETENER-DECL"],
                )
            )

    # 3. G6PD Deficiency -> Hard AVOID on Fava beans (Vicia faba)
    if "g6pd" in conditions or "g6pd_deficiency" in conditions:
        fava_terms = [t for t in rules["fava_aliases"] if _contains_term(combined_text, t)]
        if fava_terms:
            gates.append(
                HardGate(
                    code="G6PD_FAVA_BEAN",
                    category="metabolic",
                    severity="avoid",
                    title="G6PD contraindication: Fava bean (Vicia faba)",
                    matched_terms=sorted(set(fava_terms)),
                    reason=(
                        "Fava/faba beans contain vicine and convicine, which can trigger acute hemolytic anemia "
                        "in individuals with G6PD deficiency."
                    ),
                    source_ids=["LUZZATTO-G6PD-2018", "KHAZAEI-FAVA-2019"],
                )
            )

    # 4. Celiac Disease -> Hard AVOID on gluten or >20 ppm + 10-50 mg/day exposure tracking
    celiac_exposure_mg: Optional[float] = None
    if "celiac" in conditions or "celiac_disease" in conditions or "coeliac" in conditions:
        gluten_meta = allergen_catalog["gluten"]
        gluten_terms = [a for a in gluten_meta["aliases"] if _contains_term(combined_text, a)]
        gluten_ppm = label.nutrition_per_100g.gluten_ppm
        if gluten_ppm is not None:
            celiac_exposure_mg = round(gluten_ppm * label.serving_size_g / 1000.0, 3)

        ppm_exceeds = gluten_ppm is not None and gluten_ppm > rules["celiac_thresholds"]["gluten_free_ppm"]
        if gluten_terms or ppm_exceeds:
            detail_parts = []
            if gluten_terms:
                detail_parts.append(f"gluten-containing terms ({', '.join(sorted(set(gluten_terms)))})")
            if ppm_exceeds:
                detail_parts.append(f"gluten level {gluten_ppm:.1f} ppm exceeds the 20 ppm Codex threshold")
            if celiac_exposure_mg is not None:
                detail_parts.append(f"estimated exposure {celiac_exposure_mg:.2f} mg/serving (risk band 10-50 mg/day)")
            gates.append(
                HardGate(
                    code="CELIAC_GLUTEN",
                    category="celiac",
                    severity="avoid",
                    title="Celiac contraindication: Gluten exposure",
                    matched_terms=sorted(set(gluten_terms)) or [f"{gluten_ppm} ppm"],
                    reason=f"Detected {'; '.join(detail_parts)}.",
                    source_ids=["CODEX-CXS-118-1979", "CATASSI-CELIAC-2007", "FSSAI-LD-2020"],
                )
            )
        elif celiac_exposure_mg is not None and celiac_exposure_mg >= 10.0:
            sev = "avoid" if celiac_exposure_mg >= 50.0 else "caution"
            gates.append(
                HardGate(
                    code="CELIAC_TRACE_BUDGET",
                    category="celiac",
                    severity=sev,
                    title="Celiac daily gluten exposure warning",
                    matched_terms=[f"{gluten_ppm:.1f} ppm"],
                    reason=(
                        f"Even within 20 ppm, this {label.serving_size_g:.0f} g serving delivers "
                        f"{celiac_exposure_mg:.2f} mg gluten (Catassi 2007 risk band: 10 mg/day low concern, "
                        f"50 mg/day mucosal injury)."
                    ),
                    source_ids=["CATASSI-CELIAC-2007", "CODEX-CXS-118-1979"],
                )
            )

    # 5. Active Regulatory Bans / Revocations (E171 / TiO2 and E127 / FD&C Red No. 3)
    for add in additive_flags:
        if add.ins_code == "INS 171":
            gates.append(
                HardGate(
                    code="BAN_E171_TIO2",
                    category="ban",
                    severity="avoid",
                    title="Banned additive in EU: Titanium Dioxide (E171 / INS 171)",
                    matched_terms=[add.ins_code, add.e_code, add.name],
                    reason=add.note,
                    source_ids=add.source_ids,
                )
            )
        elif add.ins_code == "INS 127":
            gates.append(
                HardGate(
                    code="BAN_E127_RED3",
                    category="ban",
                    severity="avoid",
                    title="Revoked additive in US FDA: FD&C Red No. 3 (E127 / INS 127)",
                    matched_terms=[add.ins_code, add.e_code, add.name],
                    reason=add.note,
                    source_ids=add.source_ids,
                )
            )

    # 6. CKD + ACEi/ARB/finerenone -> Hyperkalemia warning on potassium salt additives (INS 508)
    has_ckd = "ckd" in conditions or "chronic_kidney_disease" in conditions
    raas_meds = _has_raas_or_finerenone(profile.medications, rules)
    ins_508 = next((a for a in additive_flags if a.ins_code == "INS 508"), None)
    if ins_508 and has_ckd and raas_meds:
        gates.append(
            HardGate(
                code="CKD_RAAS_INS508",
                category="interaction",
                severity="avoid",
                title="Hyperkalemia risk: CKD + RAAS/finerenone + Potassium chloride (INS 508)",
                matched_terms=[ins_508.ins_code, ins_508.e_code, *raas_meds],
                reason=(
                    f"Potassium salt additives (INS 508) can rapidly raise serum potassium when combined with "
                    f"chronic kidney disease and {', '.join(raas_meds)}."
                ),
                source_ids=["KDIGO-CKD-2024", "FSSAI-FA-2011"],
            )
        )
    elif ins_508 and (has_ckd or raas_meds):
        gates.append(
            HardGate(
                code="POTASSIUM_SALT_CAUTION",
                category="interaction",
                severity="caution",
                title="Potassium salt additive caution (INS 508)",
                matched_terms=[ins_508.ins_code, ins_508.e_code],
                reason=(
                    "INS 508 (potassium chloride) is used as a salt substitute. Check potassium levels with "
                    "your clinician if you have reduced kidney function or take potassium-sparing medications."
                ),
                source_ids=["KDIGO-CKD-2024"],
            )
        )

    # CKD inorganic phosphate additive warning (bioavailability ~90-100%)
    if has_ckd:
        phos_adds = [a for a in additive_flags if a.status == "phosphate_additive"]
        if phos_adds:
            names = ", ".join(f"{a.name} ({a.ins_code})" for a in phos_adds)
            gates.append(
                HardGate(
                    code="CKD_INORGANIC_PHOSPHATE",
                    category="interaction",
                    severity="caution",
                    title="CKD warning: Inorganic phosphate additives present",
                    matched_terms=[a.ins_code for a in phos_adds],
                    reason=(
                        f"Detected {names}. Inorganic phosphate additives are heavily absorbed and increase "
                        f"serum phosphorus load in CKD more than natural food phosphorus."
                    ),
                    source_ids=["KDOQI-PHOS-2020", "JECFA-PHOSPHATES-MTDI"],
                )
            )

    return gates, celiac_exposure_mg


def _resolve_daily_budgets(profile: UserProfile, rules: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Select the strictest applicable daily budget per nutrient across active conditions."""
    budgets: dict[str, dict[str, Any]] = {
        k: dict(v) for k, v in rules["daily_budgets"]["default"].items()
    }
    conditions = {_normalize_tag(c) for c in profile.conditions}
    if profile.pregnant:
        conditions.add("pregnancy")

    cond_rules = rules["daily_budgets"]["conditions"]
    for cond in conditions:
        if cond not in cond_rules:
            continue
        for nutrient, spec in cond_rules[cond].items():
            cur = budgets[nutrient]
            # Stricter rule wins (lower limit for restrictive macros, switch potassium to limit_max in CKD)
            if spec.get("direction") == "limit_max" or cur.get("direction") == "limit_max" or nutrient != "potassium_mg":
                if cur.get("direction") == "target_min" and spec.get("direction") == "limit_max":
                    budgets[nutrient] = dict(spec)
                elif spec["value"] < cur["value"]:
                    budgets[nutrient] = dict(spec)
    return budgets


def _evaluate_nutrients(
    label: ConfirmedLabel,
    budgets: dict[str, dict[str, Any]],
    rules: dict[str, Any],
) -> list[NutrientFlag]:
    tol = rules["label_tolerances"]
    low_mult = float(tol["fssai_lower_multiplier"])
    high_mult = float(tol["restrictive_upper_multiplier"])
    serving = label.serving_size_g
    nut = label.nutrition_per_100g

    specs = [
        ("sodium_mg", "Sodium", nut.sodium_mg, "mg"),
        (
            "added_sugar_g",
            "Added Sugar",
            nut.added_sugar_g if nut.added_sugar_g is not None else nut.total_sugar_g,
            "g",
        ),
        ("saturated_fat_g", "Saturated Fat", nut.saturated_fat_g, "g"),
        ("trans_fat_g", "Trans Fat", nut.trans_fat_g, "g"),
        ("potassium_mg", "Potassium", nut.potassium_mg, "mg"),
        ("phosphorus_mg", "Phosphorus", nut.phosphorus_mg, "mg"),
    ]

    flags: list[NutrientFlag] = []
    for key, display, per_100g, unit in specs:
        b = budgets[key]
        budget_val = float(b["value"])
        direction = b.get("direction", "limit_max")
        source_id = b["source_id"]

        if key == "added_sugar_g" and nut.added_sugar_g is None and nut.total_sugar_g is not None:
            fallback_prefix = "Using total sugars because added sugar was not listed. "
        else:
            fallback_prefix = ""

        if per_100g is None:
            flags.append(
                NutrientFlag(
                    nutrient=key,
                    label=display,
                    status="missing",
                    per_100g=None,
                    per_serving_point=None,
                    per_serving_low=None,
                    per_serving_high=None,
                    unit=unit,
                    daily_budget=budget_val,
                    direction=direction,
                    tolerance_note="Not declared on packet. Cannot verify exact contribution.",
                    source_id=source_id,
                )
            )
            continue

        point = round(per_100g * serving / 100.0, 2)
        low = round(point * low_mult, 2)
        high = round(point * high_mult, 2)

        pct_point = round((point / budget_val) * 100.0, 1) if budget_val > 0 else 0.0
        pct_low = round((low / budget_val) * 100.0, 1) if budget_val > 0 else 0.0
        pct_high = round((high / budget_val) * 100.0, 1) if budget_val > 0 else 0.0

        if direction == "target_min":
            status = "ok"
            tol_note = f"{fallback_prefix}Range applies FSSAI -10% floor to FDA 120% upper band. General adult potassium target."
        else:
            # Conservative evaluation uses the 1.20x upper tolerance band
            if pct_high >= 40.0 or (key == "trans_fat_g" and high >= 0.5):
                status = "high"
            elif pct_high >= 20.0 or (key == "trans_fat_g" and high >= 0.2):
                status = "caution"
            else:
                status = "ok"
            tol_note = (
                f"{fallback_prefix}Band reflects FSSAI -10% shelf-life floor ({low_mult:.2f}x) "
                f"to US FDA Class II conservative upper bound ({high_mult:.2f}x)."
            )

        flags.append(
            NutrientFlag(
                nutrient=key,
                label=display,
                status=status,
                per_100g=round(per_100g, 2),
                per_serving_point=point,
                per_serving_low=low,
                per_serving_high=high,
                unit=unit,
                daily_budget=budget_val,
                direction=direction,
                pct_budget_point=pct_point,
                pct_budget_low=pct_low,
                pct_budget_high=pct_high,
                tolerance_note=tol_note,
                source_id=source_id,
            )
        )

    return flags


def _compute_safe_portion(
    label: ConfirmedLabel,
    nutrient_flags: list[NutrientFlag],
    rules: dict[str, Any],
    hard_avoid: bool,
) -> Optional[SafePortion]:
    if hard_avoid:
        return None

    high_mult = float(rules["label_tolerances"]["restrictive_upper_multiplier"])
    # Single eating occasion cap = 1/3 of daily budget using conservative 1.20x upper bound
    occasion_share = 0.33

    best_grams: Optional[float] = None
    best_daily_grams: Optional[float] = None
    limiting_label = "No restrictive nutrient limit exceeded"

    for flag in nutrient_flags:
        if flag.direction != "limit_max" or flag.per_100g is None or flag.per_100g <= 0:
            continue
        effective_per_g = (flag.per_100g * high_mult) / 100.0
        occasion_max_g = (flag.daily_budget * occasion_share) / effective_per_g
        daily_max_g = flag.daily_budget / effective_per_g
        if best_grams is None or occasion_max_g < best_grams:
            best_grams = occasion_max_g
            best_daily_grams = daily_max_g
            limiting_label = f"{flag.label} (conservative 1.20x upper bound vs {flag.daily_budget:.0f} {flag.unit}/day)"

    if best_grams is None or best_daily_grams is None:
        return SafePortion(
            max_grams=round(label.serving_size_g, 1),
            max_servings=1.0,
            daily_max_grams=round(label.serving_size_g * 3.0, 1),
            limiting_factor="Incomplete nutrition data; defaulted to 1 labelled serving",
            basis_note="Add missing nutrient values on the label preview for a tighter calculation.",
        )

    # Cap suggestion sensibly at 3 labelled servings for practicality
    capped_grams = round(max(1.0, min(best_grams, label.serving_size_g * 3.0)), 1)
    capped_servings = round(capped_grams / label.serving_size_g, 2)
    return SafePortion(
        max_grams=capped_grams,
        max_servings=capped_servings,
        daily_max_grams=round(max(1.0, best_daily_grams), 1),
        limiting_factor=limiting_label,
        basis_note=(
            "Single-occasion ceiling is set at 33% of your daily budget using the conservative "
            "1.20x label upper bound. Does not replace medical dietary plans."
        ),
    )


def analyze_product(profile: UserProfile, label: ConfirmedLabel) -> AnalysisResponse:
    rules = load_rules_db()
    manifest = load_manifest_index()

    weight_kg, weight_fallback_used, weight_fallback_note = _resolve_weight(profile, rules)
    ingredient_items = _split_ingredients(label.ingredients_text)

    # Step 1: Detect additives & compute ordered-simplex bounds
    additive_flags = _detect_additives(
        ingredients_text=label.ingredients_text,
        ingredient_items=ingredient_items,
        rules=rules,
        weight_kg=weight_kg,
        serving_size_g=label.serving_size_g,
        explicit_ppm=label.explicit_additive_ppm,
    )

    # Step 2: Execute hard contraindications FIRST before numeric scoring
    hard_gates, celiac_exposure_mg = _evaluate_hard_gates(profile, label, additive_flags, rules)
    has_hard_avoid = any(g.severity == "avoid" for g in hard_gates)
    has_hard_caution = any(g.severity == "caution" for g in hard_gates)

    # Step 3: Evaluate nutrients with regulatory tolerance bands
    budgets = _resolve_daily_budgets(profile, rules)
    nutrient_flags = _evaluate_nutrients(label, budgets, rules)

    high_nutrients = [f for f in nutrient_flags if f.status == "high"]
    caution_nutrients = [f for f in nutrient_flags if f.status == "caution"]
    caution_additives = [a for a in additive_flags if a.severity == "caution"]

    # Step 4: Deterministic verdict assignment
    verdict: Verdict
    summary_reasons: list[str] = []

    if has_hard_avoid:
        verdict = "AVOID"
        avoid_gates = [g for g in hard_gates if g.severity == "avoid"]
        headline = avoid_gates[0].title
        for g in avoid_gates:
            summary_reasons.append(g.reason)
    elif high_nutrients or has_hard_caution or len(caution_nutrients) >= 2:
        verdict = "CAUTION_LIMIT"
        if has_hard_caution:
            headline = next(g.title for g in hard_gates if g.severity == "caution")
        elif high_nutrients:
            headline = f"High {high_nutrients[0].label.lower()} per serving"
        else:
            headline = "Multiple nutrients near daily limit"

        for g in hard_gates:
            if g.severity == "caution":
                summary_reasons.append(g.reason)
        for nf in high_nutrients:
            summary_reasons.append(
                f"{nf.label}: {nf.per_serving_point:.1f} {nf.unit} per serving "
                f"(range {nf.per_serving_low:.1f}-{nf.per_serving_high:.1f} {nf.unit}, "
                f"{nf.pct_budget_low:.0f}%-{nf.pct_budget_high:.0f}% of your {nf.daily_budget:.0f} {nf.unit} daily budget)."
            )
        for nf in caution_nutrients:
            summary_reasons.append(
                f"{nf.label}: {nf.pct_budget_low:.0f}%-{nf.pct_budget_high:.0f}% of daily budget per serving."
            )
    elif caution_nutrients or caution_additives:
        verdict = "CAUTION_LIMIT"
        if caution_nutrients:
            headline = f"Moderate-high {caution_nutrients[0].label.lower()} per serving"
            for nf in caution_nutrients:
                summary_reasons.append(
                    f"{nf.label}: {nf.pct_budget_low:.0f}%-{nf.pct_budget_high:.0f}% of daily budget per serving."
                )
        else:
            headline = f"Contains {caution_additives[0].name} ({caution_additives[0].ins_code})"
        for add in caution_additives:
            summary_reasons.append(f"{add.name} ({add.ins_code}): {add.note}")
    else:
        verdict = "OK_IN_MODERATION"
        headline = "No hard contraindications or high macro flags"
        summary_reasons.append(
            "No active allergy, metabolic, celiac, ban, or medication interaction gates were triggered "
            "for the confirmed label text."
        )
        missing_count = sum(1 for nf in nutrient_flags if nf.status == "missing")
        if missing_count:
            summary_reasons.append(
                f"{missing_count} nutrient field(s) were not listed on the packet; double-check the physical label."
            )

    if weight_fallback_used and weight_fallback_note:
        summary_reasons.append(weight_fallback_note)

    # Step 5: Safe portion (null when hard-blocked)
    safe_portion = _compute_safe_portion(label, nutrient_flags, rules, hard_avoid=has_hard_avoid)

    # Step 6: Link verified citations from manifest.jsonl
    cited_ids: set[str] = {"FSSAI-TOLERANCE-10", "US-FDA-21CFR101-9"}
    if weight_fallback_used:
        cited_ids.add("ICMR-NIN-2020")
    if additive_flags:
        cited_ids.add("ORDERED-SIMPLEX-BOUNDS")
    for g in hard_gates:
        cited_ids.update(g.source_ids)
    for nf in nutrient_flags:
        cited_ids.add(nf.source_id)
    for add in additive_flags:
        cited_ids.update(add.source_ids)

    evidence: list[EvidenceCitation] = []
    for cid in sorted(cited_ids):
        rec = manifest.get(cid)
        if not rec:
            continue
        evidence.append(
            EvidenceCitation(
                id=rec["id"],
                title=rec["title"],
                agency_or_journal=rec["agency_or_journal"],
                year=rec["year"],
                jurisdiction=rec["jurisdiction"],
                url=rec["url"],
                doi=rec.get("doi"),
                pmid=rec.get("pmid"),
                key_thresholds=rec["key_thresholds"],
                notes=rec["notes"],
            )
        )

    return AnalysisResponse(
        verdict=verdict,
        headline=headline,
        summary_reasons=summary_reasons,
        weight_used_kg=weight_kg,
        weight_fallback_used=weight_fallback_used,
        weight_fallback_note=weight_fallback_note,
        tolerance_summary=(
            "Declared restrictive nutrients are shown as a point value plus a regulatory tolerance range: "
            "FSSAI -10% shelf-life floor (0.90x) to US FDA Class II conservative upper bound (1.20x)."
        ),
        hard_gates=hard_gates,
        nutrient_flags=nutrient_flags,
        additive_flags=additive_flags,
        safe_portion=safe_portion,
        celiac_exposure_mg_per_serving=celiac_exposure_mg,
        precedence_notes=list(rules["precedence_hierarchy"]),
        evidence=evidence,
        non_diagnostic_notice=rules["non_diagnostic_notice"],
        rules_version=rules["schema_version"],
    )
