import { Html5Qrcode } from "html5-qrcode";
import { AlertCircle, Barcode, Camera, CheckCircle2, FileImage, Loader2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { extractOcrTable, lookupBarcode } from "../api";
import { EMPTY_LABEL, SAMPLE_LABELS } from "../constants";
import type { ConfirmedLabel, NutritionPer100g, TableExtractResponse } from "../types";
import { preprocessImageForOcr } from "../utils/imagePreprocess";

interface ScanScreenProps {
  label: ConfirmedLabel;
  onLabelChange: (next: ConfirmedLabel) => void;
  onAnalyze: () => Promise<void>;
  analyzing: boolean;
}

const NUTRITION_FIELDS: { key: keyof NutritionPer100g; label: string; unit: string }[] = [
  { key: "energy_kcal", label: "Energy", unit: "kcal" },
  { key: "sodium_mg", label: "Sodium", unit: "mg" },
  { key: "added_sugar_g", label: "Added sugar", unit: "g" },
  { key: "total_sugar_g", label: "Total sugar", unit: "g" },
  { key: "saturated_fat_g", label: "Saturated fat", unit: "g" },
  { key: "trans_fat_g", label: "Trans fat", unit: "g" },
  { key: "potassium_mg", label: "Potassium", unit: "mg" },
  { key: "phosphorus_mg", label: "Phosphorus", unit: "mg" },
  { key: "protein_g", label: "Protein", unit: "g" },
  { key: "fiber_g", label: "Fiber", unit: "g" },
  { key: "gluten_ppm", label: "Gluten (if tested)", unit: "ppm" },
];

export function ScanScreen({ label, onLabelChange, onAnalyze, analyzing }: ScanScreenProps) {
  const [barcodeInput, setBarcodeInput] = useState(label.barcode ?? "");
  const [scannerOpen, setScannerOpen] = useState(false);
  const [busyMessage, setBusyMessage] = useState<string | null>(null);
  const [enhancePhoto, setEnhancePhoto] = useState(false);
  const [ocrMeta, setOcrMeta] = useState<TableExtractResponse | null>(null);
  const [statusNote, setStatusNote] = useState<{ kind: "ok" | "warn"; text: string } | null>(null);
  const scannerRef = useRef<Html5Qrcode | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const stopCamera = async () => {
    const inst = scannerRef.current;
    scannerRef.current = null;
    if (inst) {
      try {
        if (inst.isScanning) await inst.stop();
        inst.clear();
      } catch {
        // Ignore teardown errors
      }
    }
    setScannerOpen(false);
  };

  useEffect(() => {
    return () => {
      void stopCamera();
    };
  }, []);

  const handleBarcodeSearch = async (codeToFetch?: string) => {
    const code = (codeToFetch ?? barcodeInput).trim();
    if (!code) return;
    setBusyMessage("Looking up barcode in Open Food Facts v3 (cached)...");
    setStatusNote(null);
    setOcrMeta(null);
    try {
      const res = await lookupBarcode(code);
      if (res.found && res.label) {
        onLabelChange(res.label);
        setBarcodeInput(res.barcode);
        setStatusNote({
          kind: "ok",
          text: `${res.message}${res.cache_hit ? " (cache hit)" : ""}`,
        });
      } else {
        setStatusNote({ kind: "warn", text: res.message });
        if (res.fallback_to_ocr) {
          // Keep photo OCR button prominent and ready
          fileInputRef.current?.focus();
        }
      }
    } catch (err) {
      setStatusNote({
        kind: "warn",
        text: err instanceof Error ? err.message : "Barcode lookup failed. Use Photo OCR instead.",
      });
    } finally {
      setBusyMessage(null);
    }
  };

  const startCamera = async () => {
    setStatusNote(null);
    setScannerOpen(true);
    setTimeout(async () => {
      try {
        const scanner = new Html5Qrcode("barcode-reader");
        scannerRef.current = scanner;
        await scanner.start(
          { facingMode: "environment" },
          { fps: 10, qrbox: { width: 240, height: 120 } },
          async (decodedText) => {
            await stopCamera();
            setBarcodeInput(decodedText);
            await handleBarcodeSearch(decodedText);
          },
          () => {}
        );
      } catch {
        setScannerOpen(false);
        setStatusNote({
          kind: "warn",
          text: "Camera unavailable. Enter barcode digits or upload a packet photo.",
        });
      }
    }, 60);
  };

  const handlePhotoUpload = async (file: File) => {
    setBusyMessage(
      enhancePhoto
        ? "Applying grayscale + contrast preprocessing and extracting nutrition table..."
        : "Extracting nutrition table (OCR only, no AI safety judgment)..."
    );
    setStatusNote(null);
    try {
      const payloadBlob = enhancePhoto ? await preprocessImageForOcr(file) : file;
      const table = await extractOcrTable(payloadBlob);
      setOcrMeta(table);

      const hasExtractedNutrients = table.nutrients.some(
        (c) => c.value_per_100g !== null || c.value_per_serving !== null
      );
      const hasExtractedText =
        table.ingredients_text.trim().length > 0 ||
        table.allergen_statement.trim().length > 0 ||
        table.serving_size_g !== null;

      if (hasExtractedNutrients || hasExtractedText) {
        // Overwrite completely so stale sample text/numbers never stay behind silently.
        const freshNutrition: NutritionPer100g = { ...EMPTY_LABEL.nutrition_per_100g };
        for (const cell of table.nutrients) {
          if (cell.key in freshNutrition) {
            freshNutrition[cell.key as keyof NutritionPer100g] = cell.value_per_100g;
          }
        }
        onLabelChange({
          product_name: "Scanned Packet (Verify Fields)",
          brand: null,
          barcode: null,
          food_category: null,
          serving_size_g: table.serving_size_g ?? 30,
          ingredients_text: table.ingredients_text,
          allergen_declaration_text: table.allergen_statement,
          nutrition_per_100g: freshNutrition,
          source: "ocr",
        });
      }

      const extractor = table.extraction_source || table.backend_used;
      if (table.validation.needs_review) {
        setStatusNote({
          kind: "warn",
          text: `Extracted via ${extractor}. Amber-highlighted cells need review against the physical pack.`,
        });
      } else if (hasExtractedNutrients || hasExtractedText) {
        setStatusNote({
          kind: "ok",
          text: `Extracted via ${extractor}. Table detected: ${table.table_detected ? "yes" : "partial"}. Blank fields were unprinted; verify before checking.`,
        });
      } else {
        setStatusNote({
          kind: "warn",
          text: `Extractor (${extractor}) found no readable table values. Retake in brighter light or fill the fields manually.`,
        });
      }
    } catch (err) {
      setStatusNote({
        kind: "warn",
        text: err instanceof Error ? err.message : "Table OCR failed.",
      });
    } finally {
      setBusyMessage(null);
    }
  };

  const reviewCellMap = new Map(
    (ocrMeta?.nutrients ?? []).map((cell) => [cell.key, cell])
  );

  const updateNutrient = (key: keyof NutritionPer100g, raw: string) => {
    onLabelChange({
      ...label,
      nutrition_per_100g: {
        ...label.nutrition_per_100g,
        [key]: raw === "" ? null : Number(raw),
      },
    });
  };

  return (
    <section className="view-enter space-y-6">
      <div className="space-y-1.5">
        <h1 className="font-serif text-2xl font-medium tracking-tight text-ink sm:text-[28px]">
          Scan & confirm packet
        </h1>
        <p className="text-sm text-muted">
          Scan a barcode (Open Food Facts v3 with local SQLite cache), upload a back-of-pack photo
          for nutrition-table OCR, or pick a sample. Unprinted cells stay blank (never assumed 0).
        </p>
      </div>

      {/* Capture toolbar */}
      <div className="rounded-lg border border-line bg-surface p-5 space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row">
          <div className="flex flex-1 gap-2">
            <input
              type="text"
              inputMode="numeric"
              value={barcodeInput}
              onChange={(e) => setBarcodeInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") void handleBarcodeSearch();
              }}
              placeholder="Barcode digits (e.g., 8901058851298)"
              className="tabular flex-1 rounded-md border border-line bg-paper/40 px-3 py-2 text-sm text-ink focus:border-ink focus:outline-none"
            />
            <button
              type="button"
              onClick={() => void handleBarcodeSearch()}
              disabled={Boolean(busyMessage)}
              className="inline-flex items-center gap-1.5 rounded-md border border-line bg-surface px-3.5 py-2 text-sm font-medium text-ink transition-colors hover:bg-paper disabled:opacity-50"
            >
              <Barcode className="h-4 w-4" />
              Lookup
            </button>
          </div>

          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => (scannerOpen ? void stopCamera() : void startCamera())}
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-md border border-line bg-paper/60 px-3.5 py-2 text-sm font-medium text-ink transition-colors hover:bg-paper sm:flex-none"
            >
              {scannerOpen ? <X className="h-4 w-4" /> : <Camera className="h-4 w-4" />}
              {scannerOpen ? "Close" : "Camera"}
            </button>

            <input
              ref={fileInputRef}
              type="file"
              accept="image/*"
              capture="environment"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) void handlePhotoUpload(file);
                e.target.value = "";
              }}
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={Boolean(busyMessage)}
              className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-md border border-line bg-paper/60 px-3.5 py-2 text-sm font-medium text-ink transition-colors hover:bg-paper disabled:opacity-50 sm:flex-none"
            >
              <FileImage className="h-4 w-4" />
              Photo OCR
            </button>
          </div>
        </div>

        <label className="inline-flex items-center gap-2 text-xs text-muted cursor-pointer">
          <input
            type="checkbox"
            checked={enhancePhoto}
            onChange={(e) => setEnhancePhoto(e.target.checked)}
            className="h-3.5 w-3.5 accent-ink"
          />
          <span>Apply grayscale + contrast filter (optional; turn off for color Gemini Vision)</span>
        </label>

        {scannerOpen && (
          <div className="overflow-hidden rounded-md border border-line bg-ink/5">
            <div id="barcode-reader" className="w-full" />
          </div>
        )}

        {busyMessage && (
          <div className="flex items-center gap-2 text-xs text-muted">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            <span>{busyMessage}</span>
          </div>
        )}

        {statusNote && (
          <div
            className={`rounded-md border px-3 py-2 text-xs leading-relaxed ${
              statusNote.kind === "ok"
                ? "border-ok-border bg-ok-bg text-ok-fg"
                : "border-limit-border bg-limit-bg text-limit-fg"
            }`}
          >
            {statusNote.text}
          </div>
        )}

        {ocrMeta && ocrMeta.legibility_notes.length > 0 && (
          <ul className="space-y-1 rounded-md border border-line bg-paper/60 px-3 py-2 text-xs text-muted">
            {ocrMeta.legibility_notes.map((n, idx) => (
              <li key={idx}>• {n}</li>
            ))}
          </ul>
        )}

        <div className="pt-1">
          <span className="text-xs text-muted">Or load a sample packet:</span>
          <div className="mt-2 flex flex-wrap gap-2">
            {SAMPLE_LABELS.map((sample) => (
              <button
                key={sample.name}
                type="button"
                onClick={() => {
                  onLabelChange(sample.label);
                  setOcrMeta(null);
                  setBarcodeInput(sample.label.barcode ?? "");
                  setStatusNote({
                    kind: "ok",
                    text: `Loaded sample: ${sample.name}. Edit any field below before checking.`,
                  });
                }}
                className="rounded-md border border-line bg-paper/50 px-2.5 py-1 text-xs text-ink transition-colors hover:border-ink"
              >
                {sample.name} <span className="text-muted">({sample.tag})</span>
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Editable review form */}
      <div className="rounded-lg border border-line bg-surface p-5 sm:p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
          <h2 className="text-xs font-medium uppercase tracking-wide text-muted">
            Editable label preview (verify before checking)
          </h2>
          <div className="flex flex-wrap items-center gap-2">
            {ocrMeta && (
              <>
                <span className="rounded border border-ink/25 bg-paper px-2 py-0.5 text-[11px] font-medium text-ink">
                  Extractor: {ocrMeta.extraction_source || ocrMeta.backend_used}
                </span>
                <span className="rounded border border-line px-2 py-0.5 text-[11px] text-muted">
                  Columns: {ocrMeta.columns_present.join(", ")}
                </span>
              </>
            )}
            <span className="rounded border border-line px-2 py-0.5 text-[11px] uppercase tracking-wide text-muted">
              {label.source}
            </span>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <label className="block space-y-1 sm:col-span-2">
            <span className="text-xs text-muted">Product name</span>
            <input
              type="text"
              value={label.product_name}
              onChange={(e) => onLabelChange({ ...label, product_name: e.target.value })}
              placeholder="e.g., Masala Instant Noodles"
              className="w-full rounded-md border border-line bg-paper/40 px-3 py-2 text-sm text-ink focus:border-ink focus:outline-none"
            />
          </label>

          <label className="block space-y-1">
            <span className="text-xs text-muted">Serving size (g)</span>
            <input
              type="number"
              min={1}
              max={2000}
              step="1"
              value={label.serving_size_g}
              onChange={(e) =>
                onLabelChange({
                  ...label,
                  serving_size_g: Math.max(1, Number(e.target.value) || 1),
                })
              }
              className="tabular w-full rounded-md border border-line bg-paper/40 px-3 py-2 text-sm text-ink focus:border-ink focus:outline-none"
            />
          </label>
        </div>

        <label className="block space-y-1">
          <span className="text-xs text-muted">
            Ingredients list (supports nested FSSAI compound ingredients in brackets)
          </span>
          <textarea
            rows={3}
            value={label.ingredients_text}
            onChange={(e) => onLabelChange({ ...label, ingredients_text: e.target.value })}
            placeholder="Wheat flour (atta), palm oil, Seasoning [Spices (turmeric, cumin), INS 621]..."
            className="w-full rounded-md border border-line bg-paper/40 px-3 py-2 text-sm text-ink focus:border-ink focus:outline-none"
          />
        </label>

        <label className="block space-y-1">
          <span className="text-xs text-muted">Allergen "Contains" box (optional)</span>
          <input
            type="text"
            value={label.allergen_declaration_text}
            onChange={(e) =>
              onLabelChange({ ...label, allergen_declaration_text: e.target.value })
            }
            placeholder="e.g., Contains wheat, milk"
            className="w-full rounded-md border border-line bg-paper/40 px-3 py-2 text-sm text-ink focus:border-ink focus:outline-none"
          />
        </label>

        <div className="space-y-2.5">
          <h3 className="text-xs font-medium uppercase tracking-wide text-muted">
            Nutrition per 100 g (amber = needs review, blank = not printed)
          </h3>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
            {NUTRITION_FIELDS.map((field) => {
              const meta = reviewCellMap.get(field.key);
              const needsReview = Boolean(meta?.needs_review);
              const isDerived = Boolean(meta?.derived);
              return (
                <label key={field.key} className="block space-y-1">
                  <span className="flex items-center justify-between gap-1 text-xs text-muted">
                    <span>
                      {field.label} ({field.unit})
                    </span>
                    {isDerived && (
                      <span className="rounded bg-paper px-1 text-[10px] text-ink">derived</span>
                    )}
                  </span>
                  <input
                    type="number"
                    min={0}
                    step="any"
                    value={label.nutrition_per_100g[field.key] ?? ""}
                    onChange={(e) => updateNutrient(field.key, e.target.value)}
                    placeholder="null"
                    className={`tabular w-full rounded-md border px-2.5 py-1.5 text-sm text-ink focus:outline-none ${
                      needsReview
                        ? "border-limit-border bg-limit-bg/70 focus:border-limit-fg"
                        : "border-line bg-paper/40 focus:border-ink"
                    }`}
                  />
                  {needsReview && meta?.review_reason && (
                    <span className="flex items-start gap-1 text-[10px] leading-tight text-limit-fg">
                      <AlertCircle className="mt-0.5 h-3 w-3 shrink-0" />
                      <span>{meta.review_reason}</span>
                    </span>
                  )}
                </label>
              );
            })}
          </div>
        </div>
      </div>

      <div className="flex flex-col-reverse items-stretch justify-between gap-3 sm:flex-row sm:items-center">
        <p className="text-xs text-muted">
          Hard contraindications execute before any ML score. Confirm fields against the physical packet.
        </p>
        <button
          type="button"
          onClick={() => void onAnalyze()}
          disabled={analyzing}
          className="inline-flex items-center justify-center gap-2 rounded-md bg-ink px-6 py-2.5 text-sm font-medium text-paper transition-opacity hover:opacity-90 disabled:opacity-60"
        >
          {analyzing ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              Checking...
            </>
          ) : (
            <>
              <CheckCircle2 className="h-4 w-4" />
              Check Product
            </>
          )}
        </button>
      </div>
    </section>
  );
}
