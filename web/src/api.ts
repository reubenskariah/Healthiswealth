import type {
  AnalysisResponse,
  BarcodeLookupResponse,
  BasketAnalyzeResponse,
  BasketItem,
  ConfirmedLabel,
  TableExtractResponse,
  UserProfile,
} from "./types";

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, "") ?? "";

export async function lookupBarcode(code: string): Promise<BarcodeLookupResponse> {
  const resp = await fetch(`${API_BASE}/api/barcode/${encodeURIComponent(code.trim())}`, {
    method: "POST",
  });
  if (!resp.ok) {
    throw new Error(`Barcode lookup failed (${resp.status})`);
  }
  return resp.json();
}

export async function extractOcrTable(file: File | Blob): Promise<TableExtractResponse> {
  const form = new FormData();
  form.append("file", file, "label.jpg");
  const resp = await fetch(`${API_BASE}/api/ocr/extract-table`, {
    method: "POST",
    body: form,
  });
  if (!resp.ok) {
    const detail = await resp.text();
    throw new Error(detail || `Table OCR request failed (${resp.status})`);
  }
  return resp.json();
}

export async function analyzeScan(
  profile: UserProfile,
  label: ConfirmedLabel
): Promise<AnalysisResponse> {
  const resp = await fetch(`${API_BASE}/api/scan/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ profile, label }),
  });
  if (!resp.ok) {
    const detail = await resp.text();
    throw new Error(detail || `Analysis failed (${resp.status})`);
  }
  return resp.json();
}

export async function analyzeBasket(
  profile: UserProfile,
  items: BasketItem[]
): Promise<BasketAnalyzeResponse> {
  const resp = await fetch(`${API_BASE}/api/basket/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ profile, items }),
  });
  if (!resp.ok) {
    const detail = await resp.text();
    throw new Error(detail || `Basket analysis failed (${resp.status})`);
  }
  return resp.json();
}
