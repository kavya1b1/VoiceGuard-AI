import { AlertTriangle, CheckCircle2, Clock, ShieldAlert, ShieldCheck, XCircle } from "lucide-react";

export function OutcomeBadge({ outcome }: { outcome: string }) {
  const styles: Record<string, string> = {
    compliant: "bg-emerald-50 text-emerald-700 border-emerald-200",
    flagged: "bg-rose-50 text-rose-700 border-rose-200",
    failed: "bg-red-100 text-red-800 border-red-300",
    review_required: "bg-orange-50 text-orange-800 border-orange-300",
    indeterminate: "bg-amber-50 text-amber-800 border-amber-200",
    pending: "bg-slate-100 text-slate-600 border-slate-200",
  };
  const cls = styles[outcome] || styles.pending;
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${cls}`}>
      {outcome === "compliant" && <CheckCircle2 className="h-3.5 w-3.5" />}
      {outcome === "flagged" && <ShieldAlert className="h-3.5 w-3.5" />}
      {outcome === "failed" && <XCircle className="h-3.5 w-3.5" />}
      {(outcome === "indeterminate" || outcome === "pending") && <Clock className="h-3.5 w-3.5" />}
      {outcome === "review_required" && <AlertTriangle className="h-3.5 w-3.5" />}
      {outcome.replace(/_/g, " ")}
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: string | null }) {
  if (!severity) return <span className="text-xs text-slate-400">—</span>;
  const styles: Record<string, string> = {
    critical: "bg-red-600 text-white border-red-700",
    high: "bg-orange-100 text-orange-800 border-orange-200",
    medium: "bg-amber-100 text-amber-800 border-amber-200",
    low: "bg-sky-100 text-sky-800 border-sky-200",
  };
  return (
    <span className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide ${styles[severity] || "bg-slate-100 text-slate-700"}`}>
      {severity}
    </span>
  );
}

export function VerificationBadge({ status }: { status: string }) {
  if (status === "verified") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
        <ShieldCheck className="h-3.5 w-3.5" />
        Verified Evidence
      </span>
    );
  }
  if (status === "rejected") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-0.5 text-xs font-semibold text-rose-700">
        <XCircle className="h-3.5 w-3.5" />
        Rejected (Unverified)
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-700">
      <AlertTriangle className="h-3.5 w-3.5" />
      {status}
    </span>
  );
}

export function RiskScoreBar({ score }: { score: number }) {
  const color =
    score >= 70 ? "bg-rose-600" : score >= 40 ? "bg-amber-500" : score > 0 ? "bg-sky-500" : "bg-emerald-500";
  return (
    <div className="flex items-center gap-2">
      <div className="h-2 w-20 overflow-hidden rounded-full bg-slate-200">
        <div className={`h-full rounded-full ${color}`} style={{ width: `${Math.min(100, Math.max(0, score))}%` }} />
      </div>
      <span className="tabular-nums text-xs font-semibold text-slate-700">{score.toFixed(1)}</span>
    </div>
  );
}

export function LoadingPanel({ label = "Loading data..." }: { label?: string }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-slate-200 bg-white py-16 text-slate-500 shadow-sm">
      <div className="h-7 w-7 animate-spin rounded-full border-2 border-slate-200 border-t-indigo-600" />
      <p className="mt-3 text-sm font-medium">{label}</p>
    </div>
  );
}

export function ErrorBanner({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="flex items-center justify-between rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
      <div className="flex items-center gap-2">
        <AlertTriangle className="h-4 w-4 shrink-0 text-rose-600" />
        <span>{message}</span>
      </div>
      {onRetry && (
        <button
          onClick={onRetry}
          className="rounded-lg border border-rose-300 bg-white px-3 py-1 text-xs font-medium text-rose-700 hover:bg-rose-100"
        >
          Retry
        </button>
      )}
    </div>
  );
}

export function formatCategory(cat: string): string {
  return cat
    .split("_")
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
}
