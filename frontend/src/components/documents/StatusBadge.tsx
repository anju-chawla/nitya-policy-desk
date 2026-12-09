import type { DocumentStatus } from "@/types/api";

export type BadgeState = DocumentStatus | "uploading" | "rate-limited";

const STYLES: Record<BadgeState, { label: string; className: string }> = {
  uploading: { label: "Uploading", className: "bg-sky-100 text-sky-800" },
  pending: { label: "Waiting to process", className: "bg-zinc-100 text-zinc-700" },
  processing: { label: "Processing", className: "bg-amber-100 text-amber-800" },
  ready: { label: "Ready", className: "bg-emerald-100 text-emerald-800" },
  failed: { label: "Failed", className: "bg-red-100 text-red-800" },
  "rate-limited": { label: "Slow down", className: "bg-orange-100 text-orange-800" },
};

export function StatusBadge({ state }: { state: BadgeState }) {
  const { label, className } = STYLES[state];
  return (
    <span
      data-testid="status-badge"
      className={`rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap ${className}`}
    >
      {label}
    </span>
  );
}
