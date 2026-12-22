import { Info } from "lucide-react";
import { NON_DIAGNOSTIC_NOTICE } from "../constants";

interface NoticeBannerProps {
  text?: string;
  compact?: boolean;
}

export function NoticeBanner({ text = NON_DIAGNOSTIC_NOTICE, compact = false }: NoticeBannerProps) {
  return (
    <aside
      role="note"
      className={`flex items-start gap-2.5 rounded-md border border-line bg-paper/70 text-muted ${
        compact ? "px-3 py-2 text-xs leading-relaxed" : "px-4 py-3 text-xs leading-relaxed"
      }`}
    >
      <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted" aria-hidden="true" />
      <p>{text}</p>
    </aside>
  );
}
