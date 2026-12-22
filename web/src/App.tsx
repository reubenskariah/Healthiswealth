import { useEffect, useState } from "react";
import { analyzeScan } from "./api";
import { BasketScreen } from "./components/BasketScreen";
import { CompareScreen } from "./components/CompareScreen";
import { HistoryScreen } from "./components/HistoryScreen";
import { ProfileScreen } from "./components/ProfileScreen";
import { ScanScreen } from "./components/ScanScreen";
import { VerdictScreen } from "./components/VerdictScreen";
import { DEFAULT_PROFILE, EMPTY_LABEL, PROFILE_STORAGE_KEY } from "./constants";
import type {
  AnalysisResponse,
  BasketItem,
  ConfirmedLabel,
  ScanHistoryEntry,
  UserProfile,
} from "./types";

type Screen = "profile" | "scan" | "verdict" | "basket" | "compare" | "history";

const BASKET_KEY = "healthiswealth.basket.v1";
const HISTORY_KEY = "healthiswealth.history.v1";

function loadJson<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

export default function App() {
  const [screen, setScreen] = useState<Screen>("profile");
  const [profile, setProfile] = useState<UserProfile>(() => ({
    ...DEFAULT_PROFILE,
    ...loadJson<Partial<UserProfile>>(PROFILE_STORAGE_KEY, {}),
  }));
  const [label, setLabel] = useState<ConfirmedLabel>(EMPTY_LABEL);
  const [result, setResult] = useState<AnalysisResponse | null>(null);
  const [basket, setBasket] = useState<BasketItem[]>(() => loadJson<BasketItem[]>(BASKET_KEY, []));
  const [history, setHistory] = useState<ScanHistoryEntry[]>(() =>
    loadJson<ScanHistoryEntry[]>(HISTORY_KEY, [])
  );
  const [analyzing, setAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    try {
      localStorage.setItem(PROFILE_STORAGE_KEY, JSON.stringify(profile));
    } catch {}
  }, [profile]);

  useEffect(() => {
    try {
      localStorage.setItem(BASKET_KEY, JSON.stringify(basket));
    } catch {}
  }, [basket]);

  useEffect(() => {
    try {
      localStorage.setItem(HISTORY_KEY, JSON.stringify(history.slice(0, 40)));
    } catch {}
  }, [history]);

  const handleAnalyze = async () => {
    setAnalyzing(true);
    setError(null);
    try {
      const response = await analyzeScan(profile, label);
      setResult(response);
      const entry: ScanHistoryEntry = {
        id: `${Date.now()}`,
        scanned_at: new Date().toISOString(),
        label,
        result: response,
      };
      setHistory((prev) => [entry, ...prev].slice(0, 40));
      setScreen("verdict");
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Could not reach the scoring API. Make sure FastAPI is running."
      );
    } finally {
      setAnalyzing(false);
    }
  };

  const tabs: { id: Screen; label: string; disabled?: boolean }[] = [
    { id: "profile", label: "Profile" },
    { id: "scan", label: "Scan" },
    { id: "verdict", label: "Verdict", disabled: !result },
    { id: "basket", label: basket.length > 0 ? `Basket (${basket.length})` : "Basket" },
    { id: "compare", label: "Compare" },
    { id: "history", label: "History" },
  ];

  return (
    <div className="min-h-screen bg-paper text-ink">
      <header className="sticky top-0 z-10 border-b border-line bg-paper">
        <div className="mx-auto flex max-w-4xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <button
            type="button"
            onClick={() => setScreen("profile")}
            className="font-serif text-lg font-medium tracking-tight text-ink"
          >
            Healthiswealth
          </button>

          <nav aria-label="Views" className="flex flex-wrap items-center gap-1">
            {tabs.map((tab) => {
              const active = screen === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  disabled={tab.disabled}
                  onClick={() => setScreen(tab.id)}
                  className={`rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors ${
                    active
                      ? "bg-ink text-paper"
                      : "text-muted hover:text-ink disabled:opacity-35 disabled:hover:text-muted"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-4xl px-4 py-6 sm:px-6 sm:py-8">
        {error && (
          <div className="mb-5 rounded-md border border-avoid-border bg-avoid-bg px-4 py-3 text-xs text-avoid-fg">
            {error}
          </div>
        )}

        {screen === "profile" && (
          <ProfileScreen
            profile={profile}
            onChange={setProfile}
            onContinue={() => {
              setScreen("scan");
              window.scrollTo({ top: 0, behavior: "smooth" });
            }}
          />
        )}

        {screen === "scan" && (
          <ScanScreen
            label={label}
            onLabelChange={setLabel}
            onAnalyze={handleAnalyze}
            analyzing={analyzing}
          />
        )}

        {screen === "verdict" && result && (
          <VerdictScreen
            result={result}
            label={label}
            onScanAnother={() => {
              setScreen("scan");
              window.scrollTo({ top: 0, behavior: "smooth" });
            }}
            onLogToday={(grams) => {
              setBasket((prev) => [...prev, { label, grams }]);
            }}
          />
        )}

        {screen === "basket" && (
          <BasketScreen
            profile={profile}
            items={basket}
            onUpdateGrams={(idx, grams) =>
              setBasket((prev) => prev.map((it, i) => (i === idx ? { ...it, grams } : it)))
            }
            onRemoveItem={(idx) => setBasket((prev) => prev.filter((_, i) => i !== idx))}
            onClear={() => setBasket([])}
          />
        )}

        {screen === "compare" && <CompareScreen history={history} />}

        {screen === "history" && (
          <HistoryScreen
            history={history}
            onOpen={(entry) => {
              setLabel(entry.label);
              setResult(entry.result);
              setScreen("verdict");
              window.scrollTo({ top: 0, behavior: "smooth" });
            }}
            onAddToBasket={(entry) => {
              setBasket((prev) => [...prev, { label: entry.label, grams: entry.label.serving_size_g }]);
              setScreen("basket");
            }}
            onClear={() => setHistory([])}
          />
        )}
      </main>
    </div>
  );
}
