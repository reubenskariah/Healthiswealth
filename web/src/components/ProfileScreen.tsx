import { ArrowRight } from "lucide-react";
import { ALLERGY_OPTIONS, CONDITION_OPTIONS, MEDICATION_OPTIONS } from "../constants";
import type { Sex, UserProfile } from "../types";
import { NoticeBanner } from "./NoticeBanner";

interface ProfileScreenProps {
  profile: UserProfile;
  onChange: (next: UserProfile) => void;
  onContinue: () => void;
}

export function ProfileScreen({ profile, onChange, onContinue }: ProfileScreenProps) {
  const toggleItem = (list: string[], id: string): string[] =>
    list.includes(id) ? list.filter((x) => x !== id) : [...list, id];

  const fallbackWeight = profile.sex === "female" ? 55 : profile.sex === "male" ? 65 : 60;

  return (
    <section className="view-enter space-y-6">
      <div className="space-y-1.5">
        <h1 className="font-serif text-2xl font-medium tracking-tight text-ink sm:text-[28px]">
          Health profile
        </h1>
        <p className="text-sm text-muted">
          Saved only in this browser. Every packet check applies your conditions, allergies, and
          medications deterministically before scoring nutrients.
        </p>
      </div>

      <NoticeBanner />

      <div className="rounded-lg border border-line bg-surface p-5 sm:p-6 space-y-6">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <label className="block space-y-1.5">
            <span className="text-xs font-medium uppercase tracking-wide text-muted">Age (years)</span>
            <input
              type="number"
              min={1}
              max={120}
              value={profile.age ?? ""}
              onChange={(e) =>
                onChange({ ...profile, age: e.target.value ? Number(e.target.value) : null })
              }
              className="tabular w-full rounded-md border border-line bg-paper/40 px-3 py-2 text-sm text-ink focus:border-ink focus:outline-none"
              placeholder="30"
            />
          </label>

          <label className="block space-y-1.5">
            <span className="text-xs font-medium uppercase tracking-wide text-muted">
              Weight (kg, optional)
            </span>
            <input
              type="number"
              min={5}
              max={350}
              step="0.5"
              value={profile.weight_kg ?? ""}
              onChange={(e) =>
                onChange({
                  ...profile,
                  weight_kg: e.target.value ? Number(e.target.value) : null,
                })
              }
              className="tabular w-full rounded-md border border-line bg-paper/40 px-3 py-2 text-sm text-ink focus:border-ink focus:outline-none"
              placeholder={`Fallback: ${fallbackWeight} kg`}
            />
          </label>

          <label className="block space-y-1.5">
            <span className="text-xs font-medium uppercase tracking-wide text-muted">Sex</span>
            <select
              value={profile.sex}
              onChange={(e) => onChange({ ...profile, sex: e.target.value as Sex })}
              className="w-full rounded-md border border-line bg-paper/40 px-3 py-2 text-sm text-ink focus:border-ink focus:outline-none"
            >
              <option value="male">Male</option>
              <option value="female">Female</option>
              <option value="other">Other / prefer not to say</option>
            </select>
          </label>
        </div>

        {profile.weight_kg === null && (
          <p className="text-xs text-muted border-l-2 border-line pl-3">
            Weight left blank: ADI limits will use the ICMR-NIN 2020 adult reference weight (
            <span className="tabular font-medium text-ink">{fallbackWeight} kg</span>).
          </p>
        )}

        <label className="flex items-center gap-2.5 text-sm text-ink cursor-pointer">
          <input
            type="checkbox"
            checked={profile.pregnant}
            onChange={(e) => onChange({ ...profile, pregnant: e.target.checked })}
            className="h-4 w-4 rounded border-line accent-ink"
          />
          <span>Currently pregnant (tightens daily added sugar guidance to 25 g/day)</span>
        </label>

        <hr className="border-line" />

        <div className="space-y-3">
          <h2 className="text-xs font-medium uppercase tracking-wide text-muted">
            Health conditions
          </h2>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {CONDITION_OPTIONS.map((opt) => {
              const checked = profile.conditions.includes(opt.id);
              return (
                <label
                  key={opt.id}
                  className={`flex items-start gap-2.5 rounded-md border px-3 py-2.5 cursor-pointer transition-colors ${
                    checked ? "border-ink bg-paper" : "border-line bg-surface hover:bg-paper/50"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() =>
                      onChange({ ...profile, conditions: toggleItem(profile.conditions, opt.id) })
                    }
                    className="mt-0.5 h-4 w-4 rounded border-line accent-ink"
                  />
                  <span className="space-y-0.5">
                    <span className="block text-sm font-medium text-ink">{opt.label}</span>
                    <span className="block text-xs text-muted">{opt.note}</span>
                  </span>
                </label>
              );
            })}
          </div>
        </div>

        <hr className="border-line" />

        <div className="space-y-3">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-xs font-medium uppercase tracking-wide text-muted">
              Allergies (includes Indian regional aliases)
            </h2>
            <span className="text-xs text-muted">
              * Not mandatory in FSSAI summary allergen boxes
            </span>
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {ALLERGY_OPTIONS.map((opt) => {
              const checked = profile.allergies.includes(opt.id);
              return (
                <label
                  key={opt.id}
                  className={`flex items-start gap-2.5 rounded-md border px-3 py-2 cursor-pointer transition-colors ${
                    checked ? "border-ink bg-paper" : "border-line bg-surface hover:bg-paper/50"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() =>
                      onChange({ ...profile, allergies: toggleItem(profile.allergies, opt.id) })
                    }
                    className="mt-0.5 h-4 w-4 rounded border-line accent-ink"
                  />
                  <span className="space-y-0.5">
                    <span className="block text-sm font-medium text-ink">
                      {opt.label}
                      {opt.blindSpot ? " *" : ""}
                    </span>
                    <span className="block text-xs text-muted">{opt.aliases}</span>
                  </span>
                </label>
              );
            })}
          </div>
        </div>

        <hr className="border-line" />

        <div className="space-y-3">
          <h2 className="text-xs font-medium uppercase tracking-wide text-muted">
            Key medications (checked for INS 508 potassium salt interaction)
          </h2>
          <div className="space-y-2">
            {MEDICATION_OPTIONS.map((opt) => {
              const checked = profile.medications.includes(opt.id);
              return (
                <label
                  key={opt.id}
                  className={`flex items-center gap-2.5 rounded-md border px-3 py-2 cursor-pointer transition-colors ${
                    checked ? "border-ink bg-paper" : "border-line bg-surface hover:bg-paper/50"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() =>
                      onChange({
                        ...profile,
                        medications: toggleItem(profile.medications, opt.id),
                      })
                    }
                    className="h-4 w-4 rounded border-line accent-ink"
                  />
                  <span className="text-sm text-ink">{opt.label}</span>
                </label>
              );
            })}
          </div>
        </div>
      </div>

      <div className="flex items-center justify-between gap-4">
        <p className="text-xs text-muted">
          {profile.conditions.length} condition(s), {profile.allergies.length} allergy(ies),{" "}
          {profile.medications.length} medication(s) active.
        </p>
        <button
          type="button"
          onClick={onContinue}
          className="inline-flex items-center gap-2 rounded-md bg-ink px-5 py-2.5 text-sm font-medium text-paper transition-opacity hover:opacity-90"
        >
          Continue to Scan
          <ArrowRight className="h-4 w-4" />
        </button>
      </div>
    </section>
  );
}
