import type {
  AnalysisResponse,
  BarcodeLookupResponse,
  ConfirmedLabel,
  OcrExtractResponse,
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

export async function extractOcrFromImage(file: File): Promise<OcrExtractResponse> {
  const form = new FormData();
  form.append("file", file);
  const resp = await fetch(`${API_BASE}/api/ocr/extract`, {
    method: "POST",
    body: form,
  });
  if (!resp.ok) {
    const detail = await resp.text();
    throw new Error(detail || `OCR request failed (${resp.status})`);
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
