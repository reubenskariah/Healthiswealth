import { useMemo, useState } from "react";
import { SAMPLE_LABELS } from "../constants";
import type { ConfirmedLabel, ScanHistoryEntry } from "../types";
import { NoticeBanner } from "./NoticeBanner";

interface CompareScreenProps {
  history: ScanHistoryEntry[];
}

export function CompareScreen({ history }: CompareScreenProps) {
  const options = useMemo(() => {
    const items: { key: string; name: string; label: ConfirmedLabel }[] = [];
    for (const h of history) {
      items.push({
        key: `hist-${h.id}`,
        name: `${h.label.product_name || "Scan"} (history)`,
        label: h.label,
      });
    }
    for (const s of SAMPLE_LABELS) {
      items.push({
        key: `sample-${s.name}`,
        name: `${s.name} (sample)`,
        label: s.label,
      });
    }
    return items;
  }, [history]);

  const [leftKey, setLeftKey] = useState(options[0]?.key ?? "");
  const [rightKey, setRightKey] = useState(options[1]?.key ?? options[0]?.key ?? "");

  const left = options.find((o) => o.key === leftKey)?.label;
  const right = options.find((o) => o.key === rightKey)?.label;

  const rows: { label: string; unit: string; get: (l: ConfirmedLabel) => number | null }[] = [
    { label: "Serving size", unit: "g", get: (l) => l.serving_size_g },
    { label: "Energy (per 100 g)", unit: "kcal", get: (l) => l.nutrition_per_100g.energy_kcal },
    { label: "Sodium (per 100 g)", unit: "mg", get: (l) => l.nutrition_per_100g.sodium_mg },
    { label: "Added sugar (per 100 g)", unit: "g", get: (l) => l.nutrition_per_100g.added_sugar_g },
    { label: "Total sugar (per 100 g)", unit: "g", get: (l) => l.nutrition_per_100g.total_sugar_g },
    { label: "Saturated fat (per 100 g)", unit: "g", get: (l) => l.nutrition_per_100g.saturated_fat_g },
    { label: "Trans fat (per 100 g)", unit: "g", get: (l) => l.nutrition_per_100g.trans_fat_g },
    { label: "Potassium (per 100 g)", unit: "mg", get: (l) => l.nutrition_per_100g.potassium_mg },
    { label: "Phosphorus (per 100 g)", unit: "mg", get: (l) => l.nutrition_per_100g.phosphorus_mg },
    { label: "Protein (per 100 g)", unit: "g", get: (l) => l.nutrition_per_100g.protein_g },
    { label: "Fiber (per 100 g)", unit: "g", get: (l) => l.nutrition_per_100g.fiber_g },
  ];

  return (
    <section className="view-enter space-y-6">
      <div className="space-y-1.5">
        <h1 className="font-serif text-2xl font-medium tracking-tight text-ink sm:text-[28px]">
          Compare two packets
        </h1>
        <p className="text-sm text-muted">
          Side-by-side comparison per 100 g from your offline scan history and sample packets.
        </p>
      </div>

      <NoticeBanner compact />

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <select
          value={leftKey}
          onChange={(e) => setLeftKey(e.target.value)}
          className="rounded-md border border-line bg-surface px-3 py-2 text-sm text-ink focus:border-ink focus:outline-none"
        >
          {options.map((o) => (
            <option key={o.key} value={o.key}>
              {o.name}
            </option>
          ))}
        </select>

        <select
          value={rightKey}
          onChange={(e) => setRightKey(e.target.value)}
          className="rounded-md border border-line bg-surface px-3 py-2 text-sm text-ink focus:border-ink focus:outline-none"
        >
          {options.map((o) => (
            <option key={o.key} value={o.key}>
              {o.name}
            </option>
          ))}
        </select>
      </div>

      {left && right && (
        <div className="overflow-x-auto rounded-lg border border-line bg-surface">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-line bg-paper/50 text-muted">
                <th className="px-4 py-3 font-medium">Metric</th>
                <th className="px-4 py-3 text-right font-medium text-ink">
                  {left.product_name || "Product A"}
                </th>
                <th className="px-4 py-3 text-right font-medium text-ink">
                  {right.product_name || "Product B"}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {rows.map((r) => {
                const lv = r.get(left);
                const rv = r.get(right);
                return (
                  <tr key={r.label}>
                    <td className="px-4 py-2.5 text-muted">{r.label}</td>
                    <td className="tabular px-4 py-2.5 text-right font-medium text-ink">
                      {lv !== null ? `${lv} ${r.unit}` : "Not listed"}
                    </td>
                    <td className="tabular px-4 py-2.5 text-right font-medium text-ink">
                      {rv !== null ? `${rv} ${r.unit}` : "Not listed"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
