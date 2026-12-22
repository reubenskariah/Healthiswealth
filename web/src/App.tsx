import { useEffect, useState } from "react";
import { analyzeScan } from "./api";
import { ProfileScreen } from "./components/ProfileScreen";
import { ScanScreen } from "./components/ScanScreen";
import { VerdictScreen } from "./components/VerdictScreen";
import { DEFAULT_PROFILE, EMPTY_LABEL, PROFILE_STORAGE_KEY } from "./constants";
import type { AnalysisResponse, ConfirmedLabel, UserProfile } from "./types";

type Screen = "profile" | "scan" | "verdict";

function loadStoredProfile(): UserProfile {
  try {
    const raw = localStorage.getItem(PROFILE_STORAGE_KEY);
    if (!raw) return DEFAULT_PROFILE;
    return { ...DEFAULT_PROFILE, ...JSON.parse(raw) };
  } catch {
    return DEFAULT_PROFILE;
  }
}

export default function App() {
  const [screen, setScreen] = useState<Screen>("profile");
  const [profile, setProfile] = useState<UserProfile>(loadStoredProfile);
  const [label, setLabel] = useState<ConfirmedLabel>(EMPTY_LABEL);
  const [result, setResult] = useState<AnalysisResponse | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    try {
      localStorage.setItem(PROFILE_STORAGE_KEY, JSON.stringify(profile));
    } catch {
      // Ignore storage quota issues
    }
  }, [profile]);

  const handleAnalyze = async () => {
    setAnalyzing(true);
    setError(null);
    try {
      const response = await analyzeScan(profile, label);
      setResult(response);
      setScreen("verdict");
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Could not reach the scoring API. Make sure the FastAPI server is running."
      );
    } finally {
      setAnalyzing(false);
    }
  };

  const tabs: { id: Screen; label: string; disabled?: boolean }[] = [
    { id: "profile", label: "1. Profile" },
    { id: "scan", label: "2. Scan" },
    { id: "verdict", label: "3. Verdict", disabled: !result },
  ];

  return (
    <div className="min-h-screen bg-paper text-ink">
      <header className="sticky top-0 z-10 border-b border-line bg-paper">
        <div className="mx-auto flex max-w-3xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <button
            type="button"
            onClick={() => setScreen("profile")}
            className="font-serif text-lg font-medium tracking-tight text-ink"
          >
            Healthiswealth
          </button>

          <nav aria-label="Steps" className="flex items-center gap-1">
            {tabs.map((tab) => {
              const active = screen === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  disabled={tab.disabled}
                  onClick={() => setScreen(tab.id)}
                  className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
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

      <main className="mx-auto max-w-3xl px-4 py-6 sm:px-6 sm:py-8">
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
          />
        )}
      </main>
    </div>
  );
}
