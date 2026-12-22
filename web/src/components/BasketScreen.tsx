import { Loader2, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { analyzeBasket } from "../api";
import type { BasketAnalyzeResponse, BasketItem, UserProfile } from "../types";
import { NoticeBanner } from "./NoticeBanner";

interface BasketScreenProps {
  profile: UserProfile;
  items: BasketItem[];
  onUpdateGrams: (index: number, grams: number) => void;
  onRemoveItem: (index: number) => void;
  onClear: () => void;
}

export function BasketScreen({
  profile,
  items,
  onUpdateGrams,
  onRemoveItem,
  onClear,
}: BasketScreenProps) {
  const [analysis, setAnalysis] = useState<BasketAnalyzeResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (items.length === 0) {
      setAnalysis(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    analyzeBasket(profile, items)
      .then((res) => {
        if (!cancelled) setAnalysis(res);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Could not analyze basket.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [profile, items]);

  return (
    <section className="view-enter space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="space-y-1.5">
          <h1 className="font-serif text-2xl font-medium tracking-tight text-ink sm:text-[28px]">
            Daily basket
          </h1>
          <p className="text-sm text-muted">
            Cumulative daily budget tracking across all packets logged today.
          </p>
        </div>
        {items.length > 0 && (
          <button
            type="button"
            onClick={onClear}
            className="text-xs text-muted underline hover:text-ink"
          >
            Clear today's log
          </button>
        )}
      </div>

      <NoticeBanner compact />

      {items.length === 0 ? (
        <div className="rounded-lg border border-line bg-surface p-8 text-center text-sm text-muted">
          No packets logged yet. Scan a product and click <strong>Log Today</strong> on the Verdict
          screen to track cumulative intake.
        </div>
      ) : (
        <>
          <div className="rounded-lg border border-line bg-surface divide-y divide-line">
            {items.map((item, idx) => (
              <div
                key={`${item.label.product_name}-${idx}`}
                className="flex flex-wrap items-center justify-between gap-3 px-4 py-3"
              >
                <div>
                  <div className="text-sm font-medium text-ink">
                    {item.label.product_name || "Scanned Packet"}
                  </div>
                  <div className="text-xs text-muted">
                    Labelled serving: <span className="tabular">{item.label.serving_size_g} g</span>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <input
                    type="number"
                    min={1}
                    max={2000}
                    value={item.grams}
                    onChange={(e) => onUpdateGrams(idx, Math.max(1, Number(e.target.value) || 1))}
                    className="tabular w-20 rounded border border-line bg-paper/40 px-2 py-1 text-right text-sm text-ink focus:border-ink focus:outline-none"
                    aria-label={`Grams for ${item.label.product_name}`}
                  />
                  <span className="text-xs text-muted">g</span>
                  <button
                    type="button"
                    onClick={() => onRemoveItem(idx)}
                    className="rounded p-1 text-muted hover:bg-paper hover:text-avoid-fg"
                    aria-label="Remove item"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>

          {loading && (
            <div className="flex items-center gap-2 text-xs text-muted">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              <span>Recalculating cumulative budgets...</span>
            </div>
          )}

          {error && (
            <div className="rounded-md border border-avoid-border bg-avoid-bg px-4 py-3 text-xs text-avoid-fg">
              {error}
            </div>
          )}

          {analysis && (
            <div className="space-y-5">
              <div
                className={`rounded-lg border px-5 py-4 ${
                  analysis.overall_verdict === "AVOID"
                    ? "border-avoid-border bg-avoid-bg text-avoid-fg"
                    : analysis.overall_verdict === "CAUTION_LIMIT"
                    ? "border-limit-border bg-limit-bg text-limit-fg"
                    : "border-ok-border bg-ok-bg text-ok-fg"
                }`}
              >
                <div className="text-xs font-semibold uppercase tracking-wider">
                  Cumulative status: {analysis.overall_verdict.replace(/_/g, " ")}
                </div>
                <p className="mt-1 text-xs text-ink/80">
                  Across {analysis.item_count} packet(s) with 0.90x to 1.20x tolerance bounds.
                </p>
              </div>

              <div className="rounded-lg border border-line bg-surface p-5 space-y-4">
                <h2 className="text-xs font-medium uppercase tracking-wide text-muted">
                  Cumulative daily budget
                </h2>
                <div className="space-y-3">
                  {analysis.nutrient_totals.map((nt) => {
                    const barPct = Math.min(100, nt.pct_budget_high);
                    const barClass =
                      nt.status === "high"
                        ? "bg-avoid-fg"
                        : nt.status === "caution"
                        ? "bg-limit-fg"
                        : "bg-ok-fg";
                    return (
                      <div key={nt.nutrient} className="space-y-1">
                        <div className="flex items-baseline justify-between text-xs">
                          <span className="font-medium text-ink">{nt.label}</span>
                          <span className="tabular text-muted">
                            {nt.total_low.toFixed(1)} to {nt.total_high.toFixed(1)} {nt.unit} /{" "}
                            {nt.daily_budget} {nt.unit} ({nt.pct_budget_low.toFixed(0)}%-
                            {nt.pct_budget_high.toFixed(0)}%)
                          </span>
                        </div>
                        <div className="h-2 w-full overflow-hidden rounded-full bg-paper">
                          <div
                            className={`h-full transition-all duration-300 ${barClass}`}
                            style={{ width: `${barPct}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {analysis.swap_suggestions.length > 0 && (
                <div className="rounded-lg border border-line bg-surface p-5 space-y-3">
                  <h2 className="text-xs font-medium uppercase tracking-wide text-muted">
                    Swap suggestions
                  </h2>
                  <ul className="space-y-2 text-xs leading-relaxed text-ink">
                    {analysis.swap_suggestions.map((sw, idx) => (
                      <li key={idx} className="rounded border border-line bg-paper/60 px-3 py-2">
                        <strong className="font-medium">{sw.limiting_nutrient}:</strong>{" "}
                        {sw.suggestion}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
