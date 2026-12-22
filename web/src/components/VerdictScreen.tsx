import {
  AlertTriangle,
  ArrowLeft,
  Ban,
  CheckCircle2,
  ChevronDown,
  Download,
  ExternalLink,
  Plus,
} from "lucide-react";
import { useMemo, useState } from "react";
import type { AnalysisResponse, ConfirmedLabel } from "../types";
import { NoticeBanner } from "./NoticeBanner";

interface VerdictScreenProps {
  result: AnalysisResponse;
  label: ConfirmedLabel;
  onScanAnother: () => void;
  onLogToday: (grams: number) => void;
}

const VERDICT_META = {
  OK_IN_MODERATION: {
    badge: "OK IN MODERATION",
    stripClass: "border-ok-border bg-ok-bg text-ok-fg",
    Icon: CheckCircle2,
  },
  CAUTION_LIMIT: {
    badge: "CAUTION / LIMIT",
    stripClass: "border-limit-border bg-limit-bg text-limit-fg",
    Icon: AlertTriangle,
  },
  AVOID: {
    badge: "AVOID",
    stripClass: "border-avoid-border bg-avoid-bg text-avoid-fg",
    Icon: Ban,
  },
} as const;

export function VerdictScreen({ result, label, onScanAnother, onLogToday }: VerdictScreenProps) {
  const meta = VERDICT_META[result.verdict];
  const StatusIcon = meta.Icon;

  const initialPortion = result.safe_portion
    ? Math.min(label.serving_size_g, result.safe_portion.max_grams)
    : label.serving_size_g;

  const [portionGrams, setPortionGrams] = useState<number>(Math.max(1, Math.round(initialPortion)));
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [loggedFeedback, setLoggedFeedback] = useState(false);

  const sliderMax = useMemo(() => {
    const base = result.safe_portion?.daily_max_grams ?? label.serving_size_g * 2;
    return Math.max(Math.round(label.serving_size_g * 2), Math.min(Math.round(base * 1.1), 500));
  }, [label.serving_size_g, result.safe_portion]);

  const scaledNutrients = useMemo(() => {
    const ratio = portionGrams / label.serving_size_g;
    return result.nutrient_flags
      .filter((nf) => nf.per_serving_low !== null && nf.per_serving_high !== null)
      .map((nf) => ({
        ...nf,
        scaledLow: (nf.per_serving_low ?? 0) * ratio,
        scaledHigh: (nf.per_serving_high ?? 0) * ratio,
        scaledPctLow: (nf.pct_budget_low ?? 0) * ratio,
        scaledPctHigh: (nf.pct_budget_high ?? 0) * ratio,
      }));
  }, [portionGrams, label.serving_size_g, result.nutrient_flags]);

  const handleLog = () => {
    onLogToday(portionGrams);
    setLoggedFeedback(true);
    setTimeout(() => setLoggedFeedback(false), 1800);
  };

  const handleExport = () => {
    const lines = [
      `Healthiswealth Packet Summary`,
      `Product: ${label.product_name || "Unnamed Product"}`,
      `Verdict: ${meta.badge}`,
      `Headline: ${result.headline}`,
      `Serving checked: ${label.serving_size_g} g`,
      `Body weight used: ${result.weight_used_kg} kg${result.weight_fallback_used ? " (ICMR-NIN 2020 reference fallback)" : ""}`,
      `Tolerance source: ${result.jurisdiction_tolerance_source}`,
      result.ml_risk_score !== null
        ? `Advisory monotonic ML score: ${(result.ml_risk_score * 100).toFixed(0)}% (${result.ml_risk_band}, ${result.ml_model_backend})`
        : "",
      "",
      "Reasons:",
      ...result.summary_reasons.map((r) => `- ${r}`),
      "",
      result.safe_portion
        ? `Suggested max portion (single occasion): ${result.safe_portion.max_grams} g (${result.safe_portion.max_servings} servings)`
        : "Suggested max portion: None (hard contraindication or ban triggered)",
      "",
      "Citations:",
      ...result.evidence.map((e) => `- [${e.id}] ${e.title} (${e.agency_or_journal}, ${e.year}) ${e.url}`),
      "",
      result.non_diagnostic_notice,
    ];
    const blob = new Blob([lines.join("\n")], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `healthiswealth-${(label.product_name || "scan").toLowerCase().replace(/[^a-z0-9]+/g, "-")}.txt`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <section className="view-enter space-y-6">
      {/* Top verdict strip */}
      <div className={`rounded-lg border p-5 sm:p-6 ${meta.stripClass}`}>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-wider">
              <StatusIcon className="h-4 w-4" aria-hidden="true" />
              <span>{meta.badge}</span>
            </div>
            <h1 className="font-serif text-2xl font-medium tracking-tight text-ink sm:text-[28px]">
              {result.headline}
            </h1>
            <p className="text-sm text-ink/80">
              {label.product_name || "Scanned Product"} ·{" "}
              <span className="tabular">{label.serving_size_g} g</span> labelled serving
              {result.parsed_ingredient_count > 0 && (
                <span> · {result.parsed_ingredient_count} parsed ingredients</span>
              )}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={handleLog}
              className="inline-flex items-center gap-1.5 rounded-md bg-ink px-3 py-1.5 text-xs font-medium text-paper transition-opacity hover:opacity-90"
            >
              <Plus className="h-3.5 w-3.5" />
              {loggedFeedback ? `Logged ${portionGrams} g` : `Log Today (${portionGrams} g)`}
            </button>
            <button
              type="button"
              onClick={handleExport}
              className="inline-flex items-center gap-1.5 rounded-md border border-current/25 bg-white/75 px-3 py-1.5 text-xs font-medium text-ink transition-colors hover:bg-white"
            >
              <Download className="h-3.5 w-3.5" />
              Export
            </button>
            <button
              type="button"
              onClick={onScanAnother}
              className="inline-flex items-center gap-1.5 rounded-md border border-current/25 bg-white/75 px-3 py-1.5 text-xs font-medium text-ink transition-colors hover:bg-white"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Edit / Next
            </button>
          </div>
        </div>
      </div>

      {/* Plain-English Why Breakdown */}
      <div className="rounded-lg border border-line bg-surface p-5 sm:p-6 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-xs font-medium uppercase tracking-wide text-muted">
            Why this verdict
          </h2>
          {result.ml_risk_score !== null && (
            <span className="tabular text-xs text-muted">
              Advisory risk score: <strong className="text-ink">{(result.ml_risk_score * 100).toFixed(0)}%</strong> ({result.ml_risk_band})
            </span>
          )}
        </div>
        <ul className="space-y-2 text-sm leading-relaxed text-ink">
          {result.summary_reasons.map((reason, idx) => (
            <li key={idx} className="flex items-start gap-2.5">
              <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-ink/50" />
              <span>{reason}</span>
            </li>
          ))}
        </ul>

        {result.weight_fallback_used && result.weight_fallback_note && (
          <p className="mt-2 rounded border border-line bg-paper/70 px-3 py-2 text-xs text-muted">
            {result.weight_fallback_note}
          </p>
        )}
      </div>

      {/* Hard Contraindications / Bans / FSSAI Blind-Spot Warnings */}
      {result.hard_gates.length > 0 && (
        <div className="rounded-lg border border-line bg-surface p-5 sm:p-6 space-y-3">
          <h2 className="text-xs font-medium uppercase tracking-wide text-muted">
            Triggered clinical, allergy, trans-fat, and ban gates
          </h2>
          <div className="space-y-3">
            {result.hard_gates.map((gate) => (
              <div
                key={gate.code}
                className={`rounded-md border px-4 py-3 space-y-1.5 ${
                  gate.severity === "avoid"
                    ? "border-avoid-border bg-avoid-bg/60"
                    : "border-limit-border bg-limit-bg/60"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-sm font-medium text-ink">{gate.title}</span>
                  <span className="rounded border border-ink/15 bg-white/75 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-ink">
                    {gate.category}
                  </span>
                </div>
                <p className="text-xs leading-relaxed text-ink/85">{gate.reason}</p>
                {gate.fssai_blind_spot_warning && (
                  <p className="border-t border-avoid-border/60 pt-1.5 text-xs font-medium text-avoid-fg">
                    {gate.fssai_blind_spot_warning}
                  </p>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* VITAL 4.0 ED05 Allergen Hazard Quotients */}
      {result.allergen_hazard_quotients.length > 0 && (
        <div className="rounded-lg border border-line bg-surface p-5 sm:p-6 space-y-3">
          <h2 className="text-xs font-medium uppercase tracking-wide text-muted">
            VITAL 4.0 ED05 allergen hazard quotients
          </h2>
          <div className="divide-y divide-line">
            {result.allergen_hazard_quotients.map((hq) => (
              <div key={hq.allergen} className="flex flex-wrap items-baseline justify-between gap-2 py-2 text-xs">
                <span className="font-medium text-ink">{hq.allergen}</span>
                <span className="tabular text-muted">
                  ED05: {hq.ed05_mg_protein ?? "N/A"} mg protein
                  {hq.hazard_quotient !== null ? ` · HQ upper bound: ${hq.hazard_quotient}` : ""}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Safe Portion Slider */}
      <div className="rounded-lg border border-line bg-surface p-5 sm:p-6 space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-xs font-medium uppercase tracking-wide text-muted">
            How much can I eat?
          </h2>
          {result.safe_portion && (
            <span className="tabular text-xs text-muted">
              Suggested max: <strong className="font-medium text-ink">{result.safe_portion.max_grams} g</strong>{" "}
              ({result.safe_portion.max_servings} serving)
            </span>
          )}
        </div>

        {result.safe_portion === null ? (
          <div className="rounded-md border border-avoid-border bg-avoid-bg px-4 py-3 text-sm text-avoid-fg">
            No safe portion calculated because a hard contraindication, allergen, or active ban
            rule was triggered.
          </div>
        ) : (
          <div className="space-y-4">
            <div className="space-y-2">
              <div className="flex items-baseline justify-between">
                <span className="tabular text-2xl font-medium text-ink">{portionGrams} g</span>
                <span className="tabular text-xs text-muted">
                  {(portionGrams / label.serving_size_g).toFixed(2)} labelled servings
                  {portionGrams > result.safe_portion.max_grams
                    ? " (above suggested limit)"
                    : " (within suggested limit)"}
                </span>
              </div>
              <input
                type="range"
                min={5}
                max={sliderMax}
                step={5}
                value={portionGrams}
                onChange={(e) => setPortionGrams(Number(e.target.value))}
                className="clinical-slider"
                aria-label="Portion size in grams"
              />
              <p className="text-xs text-muted">
                Limiting factor: {result.safe_portion.limiting_factor}. {result.safe_portion.basis_note}
              </p>
            </div>

            {scaledNutrients.length > 0 && (
              <div className="overflow-x-auto border-t border-line pt-3">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-line text-muted">
                      <th className="pb-2 pr-3 font-medium">Nutrient</th>
                      <th className="pb-2 px-3 font-medium text-right">Range ({portionGrams} g)</th>
                      <th className="pb-2 pl-3 font-medium text-right">% of daily budget</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line/70">
                    {scaledNutrients.map((nf) => (
                      <tr key={nf.nutrient}>
                        <td className="py-2 pr-3 font-medium text-ink">{nf.label}</td>
                        <td className="tabular py-2 px-3 text-right text-ink">
                          {nf.scaledLow.toFixed(1)} to {nf.scaledHigh.toFixed(1)} {nf.unit}
                        </td>
                        <td
                          className={`tabular py-2 pl-3 text-right font-medium ${
                            nf.direction === "limit_max" && nf.scaledPctHigh >= 40
                              ? "text-avoid-fg"
                              : nf.direction === "limit_max" && nf.scaledPctHigh >= 20
                              ? "text-limit-fg"
                              : "text-ok-fg"
                          }`}
                        >
                          {nf.scaledPctLow.toFixed(0)}% to {nf.scaledPctHigh.toFixed(0)}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Nutrient Tolerance Band Table */}
      <div className="rounded-lg border border-line bg-surface p-5 sm:p-6 space-y-3">
        <div className="space-y-1">
          <h2 className="text-xs font-medium uppercase tracking-wide text-muted">
            Nutrient profile per {label.serving_size_g} g serving
          </h2>
          <p className="text-xs text-muted">{result.jurisdiction_tolerance_source}</p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-line text-muted">
                <th className="pb-2 pr-3 font-medium">Nutrient</th>
                <th className="pb-2 px-3 font-medium text-right">Per 100 g</th>
                <th className="pb-2 px-3 font-medium text-right">Serving (0.9x to 1.2x)</th>
                <th className="pb-2 px-3 font-medium text-right">Daily budget</th>
                <th className="pb-2 pl-3 font-medium text-right">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line/70">
              {result.nutrient_flags.map((nf) => (
                <tr key={nf.nutrient}>
                  <td className="py-2 pr-3 font-medium text-ink">{nf.label}</td>
                  <td className="tabular py-2 px-3 text-right text-muted">
                    {nf.per_100g !== null ? `${nf.per_100g} ${nf.unit}` : "Not listed"}
                  </td>
                  <td className="tabular py-2 px-3 text-right text-ink">
                    {nf.per_serving_low !== null && nf.per_serving_high !== null
                      ? `${nf.per_serving_low} - ${nf.per_serving_high} ${nf.unit}`
                      : "Unknown"}
                  </td>
                  <td className="tabular py-2 px-3 text-right text-muted">
                    {nf.daily_budget} {nf.unit}
                  </td>
                  <td className="py-2 pl-3 text-right">
                    <span
                      className={`inline-block rounded px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide ${
                        nf.status === "high"
                          ? "bg-avoid-bg text-avoid-fg"
                          : nf.status === "caution"
                          ? "bg-limit-bg text-limit-fg"
                          : nf.status === "ok"
                          ? "bg-ok-bg text-ok-fg"
                          : "bg-paper text-muted"
                      }`}
                    >
                      {nf.status}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Additives Detected */}
      {result.additive_flags.length > 0 && (
        <div className="rounded-lg border border-line bg-surface p-5 sm:p-6 space-y-3">
          <h2 className="text-xs font-medium uppercase tracking-wide text-muted">
            Additives detected (INS / E codes with ordered-simplex bounds)
          </h2>
          <div className="divide-y divide-line">
            {result.additive_flags.map((add) => (
              <div key={add.ins_code} className="space-y-1 py-3 first:pt-0 last:pb-0">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-sm font-medium text-ink">
                    {add.name}{" "}
                    <span className="tabular font-normal text-muted">
                      ({add.ins_code} / {add.e_code})
                    </span>
                  </div>
                  <span
                    className={`rounded px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide ${
                      add.severity === "avoid"
                        ? "bg-avoid-bg text-avoid-fg"
                        : add.severity === "caution"
                        ? "bg-limit-bg text-limit-fg"
                        : "bg-paper text-muted"
                    }`}
                  >
                    {add.severity}
                  </span>
                </div>
                <p className="text-xs text-ink/85">{add.note}</p>
                <p className="tabular text-xs text-muted">
                  {add.adi_mg_per_day_for_user !== null
                    ? `Your ADI: ${add.adi_mg_per_day_for_user} mg/day (${add.adi_mg_per_kg_bw} mg/kg × ${result.weight_used_kg} kg). `
                    : ""}
                  {add.uncertainty_note}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Collapsible Sources & Science Drawer */}
      <div className="rounded-lg border border-line bg-surface">
        <button
          type="button"
          onClick={() => setSourcesOpen((v) => !v)}
          aria-expanded={sourcesOpen}
          className="flex w-full items-center justify-between px-5 py-4 text-left"
        >
          <span className="text-sm font-medium text-ink">
            Sources & Science ({result.evidence.length} citations)
          </span>
          <ChevronDown
            className={`h-4 w-4 text-muted transition-transform duration-200 ${
              sourcesOpen ? "rotate-180" : ""
            }`}
          />
        </button>

        <div className="accordion-body" data-open={sourcesOpen}>
          <div className="accordion-inner">
            <div className="space-y-5 border-t border-line px-5 pb-5 pt-4">
              {result.ml_model_backend && (
                <p className="rounded border border-line bg-paper/60 px-3 py-2 text-xs text-muted">
                  Monotonic ML scorer: <strong className="text-ink">{result.ml_model_backend}</strong>.
                  Executed strictly after deterministic clinical and regulatory hard gates.
                </p>
              )}

              <div className="space-y-1.5">
                <h3 className="text-xs font-medium uppercase tracking-wide text-muted">
                  Conflict-resolution precedence order
                </h3>
                <ol className="space-y-1 text-xs text-muted">
                  {result.precedence_notes.map((step) => (
                    <li key={step}>{step}</li>
                  ))}
                </ol>
              </div>

              <div className="space-y-2.5">
                <h3 className="text-xs font-medium uppercase tracking-wide text-muted">
                  Verified primary sources (Rules v{result.rules_version})
                </h3>
                <ul className="divide-y divide-line">
                  {result.evidence.map((ev) => (
                    <li key={ev.id} className="space-y-1 py-2.5 first:pt-0 last:pb-0">
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <a
                          href={ev.url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-sm font-medium text-ink hover:underline"
                        >
                          {ev.title}
                          <ExternalLink className="h-3 w-3 shrink-0 text-muted" />
                        </a>
                        <span className="tabular text-[11px] text-muted">
                          {ev.id} · {ev.jurisdiction} · {ev.year}
                        </span>
                      </div>
                      <p className="text-xs text-muted">
                        <span className="font-medium text-ink/80">{ev.agency_or_journal}.</span>{" "}
                        {ev.key_thresholds}
                      </p>
                      {ev.doi && <p className="tabular text-[11px] text-muted">DOI: {ev.doi}</p>}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </div>
      </div>

      <NoticeBanner text={result.non_diagnostic_notice} />
    </section>
  );
}
