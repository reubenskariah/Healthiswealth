import { Plus } from "lucide-react";
import type { ScanHistoryEntry } from "../types";
import { NoticeBanner } from "./NoticeBanner";

interface HistoryScreenProps {
  history: ScanHistoryEntry[];
  onOpen: (entry: ScanHistoryEntry) => void;
  onAddToBasket: (entry: ScanHistoryEntry) => void;
  onClear: () => void;
}

export function HistoryScreen({ history, onOpen, onAddToBasket, onClear }: HistoryScreenProps) {
  return (
    <section className="view-enter space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="space-y-1.5">
          <h1 className="font-serif text-2xl font-medium tracking-tight text-ink sm:text-[28px]">
            Scan history
          </h1>
          <p className="text-sm text-muted">
            Stored offline in this browser. Never uploaded to a server.
          </p>
        </div>
        {history.length > 0 && (
          <button
            type="button"
            onClick={onClear}
            className="text-xs text-muted underline hover:text-ink"
          >
            Clear history
          </button>
        )}
      </div>

      <NoticeBanner compact />

      {history.length === 0 ? (
        <div className="rounded-lg border border-line bg-surface p-8 text-center text-sm text-muted">
          No scans saved yet. Check a product to store it here for offline review and comparison.
        </div>
      ) : (
        <div className="divide-y divide-line rounded-lg border border-line bg-surface">
          {history.map((entry) => {
            const badgeClass =
              entry.result.verdict === "AVOID"
                ? "bg-avoid-bg text-avoid-fg"
                : entry.result.verdict === "CAUTION_LIMIT"
                ? "bg-limit-bg text-limit-fg"
                : "bg-ok-bg text-ok-fg";
            return (
              <div
                key={entry.id}
                className="flex flex-wrap items-center justify-between gap-3 px-4 py-3.5"
              >
                <div className="space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-medium text-ink">
                      {entry.label.product_name || "Scanned Packet"}
                    </span>
                    <span
                      className={`rounded px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide ${badgeClass}`}
                    >
                      {entry.result.verdict.replace(/_/g, " ")}
                    </span>
                  </div>
                  <p className="tabular text-xs text-muted">
                    {new Date(entry.scanned_at).toLocaleString()} · {entry.label.serving_size_g} g serving
                  </p>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => onAddToBasket(entry)}
                    className="inline-flex items-center gap-1 rounded border border-line px-2.5 py-1 text-xs text-ink hover:bg-paper"
                  >
                    <Plus className="h-3 w-3" />
                    Log
                  </button>
                  <button
                    type="button"
                    onClick={() => onOpen(entry)}
                    className="rounded bg-ink px-3 py-1 text-xs font-medium text-paper hover:opacity-90"
                  >
                    Open
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
