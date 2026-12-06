import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, CheckCircle2, RefreshCw, ShieldAlert, XCircle } from "lucide-react";
import {
  ErrorBanner,
  formatCategory,
  LoadingPanel,
  OutcomeBadge,
  SeverityBadge,
  VerificationBadge,
} from "../components/StatusBadges";
import { apiClient } from "../services/apiClient";
import type { AuditEvent, AuditFinding, ConversationDetail } from "../types/api";

function formatTs(sec: number | null): string {
  if (sec === null || sec === undefined) return "--:--";
  const m = Math.floor(sec / 60);
  const s = (sec % 60).toFixed(1).padStart(4, "0");
  return `${String(m).padStart(2, "0")}:${s}`;
}

export function ConversationDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [conv, setConv] = useState<ConversationDetail | null>(null);
  const [findings, setFindings] = useState<AuditFinding[]>([]);
  const [trail, setTrail] = useState<AuditEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [reprocessing, setReprocessing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      const [c, f, t] = await Promise.all([
        apiClient.getConversationDetail(id),
        apiClient.getConversationFindings(id),
        apiClient.getConversationAuditTrail(id),
      ]);
      setConv(c);
      setFindings(f);
      setTrail(t);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load conversation details.");
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleReprocess = async () => {
    if (!id) return;
    setReprocessing(true);
    try {
      await apiClient.reprocessConversation(id, true);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reprocess failed.");
    } finally {
      setReprocessing(false);
    }
  };

  if (loading) return <LoadingPanel label="Loading conversation audit dossier..." />;
  if (error || !conv) return <ErrorBanner message={error || "Not found"} onRetry={loadAll} />;

  const verifiedQuotes = findings
    .filter((f) => f.verification_status === "verified")
    .map((f) => f.evidence_quote.trim().toLowerCase());

  const segmentHasViolation = (text: string) => {
    const low = text.trim().toLowerCase();
    return verifiedQuotes.some((q) => q && (low.includes(q) || q.includes(low)));
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <Link
            to="/conversations"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Back
          </Link>
          <div>
            <div className="flex items-center gap-2.5">
              <h1 className="font-mono text-xl font-bold text-slate-900">
                {conv.external_call_id || conv.id}
              </h1>
              <OutcomeBadge outcome={conv.compliance_outcome} />
              <SeverityBadge severity={conv.highest_severity} />
              {conv.is_synthetic && (
                <span className="rounded bg-slate-200 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                  Synthetic Demo Data
                </span>
              )}
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-2" data-testid="transcription-provenance">
              <span
                className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                  conv.transcription_simulated
                    ? "bg-amber-100 text-amber-900"
                    : "bg-emerald-50 text-emerald-800"
                }`}
                title={
                  conv.transcription_simulated
                    ? "This transcript was NOT produced by speech recognition of the audio (supplied by the caller / demo mode)."
                    : "Transcript text came from the stated source."
                }
              >
                Transcription: <span className="font-mono">{conv.transcription_provider || "none"}</span>
                {conv.transcription_simulated === true && " · SIMULATED"}
                {conv.transcription_simulated === false && " · not simulated"}
              </span>
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              Agent: <span className="font-medium text-slate-700">{conv.external_agent_id || "default"}</span> ·
              Source: <span className="font-medium">{conv.source}</span> · Evaluator:{" "}
              <span className="font-mono">{conv.evaluator_version || "n/a"}</span>
            </p>
          </div>
        </div>

        <button
          onClick={handleReprocess}
          disabled={reprocessing}
          className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${reprocessing ? "animate-spin" : ""}`} />
          {reprocessing ? "Reprocessing..." : "Re-run Audit"}
        </button>
      </div>

      {/* Metadata Summary Strip */}
      <div className="grid grid-cols-2 gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:grid-cols-5">
        <div>
          <div className="text-[11px] uppercase text-slate-500">Risk Index (0-100)</div>
          <div className="mt-1 tabular-nums text-xl font-bold text-slate-900">{conv.risk_score.toFixed(1)}</div>
          <div className="text-[10px] text-slate-400">Heuristic index (not probability)</div>
        </div>
        <div>
          <div className="text-[11px] uppercase text-slate-500">Audit Status</div>
          <div className="mt-1 text-sm font-semibold capitalize text-slate-800">{conv.audit_status}</div>
        </div>
        <div>
          <div className="text-[11px] uppercase text-slate-500">Verified Violations</div>
          <div className="mt-1 tabular-nums text-xl font-bold text-rose-600">{conv.verified_violation_count}</div>
        </div>
        <div>
          <div className="text-[11px] uppercase text-slate-500">Rejected Findings</div>
          <div className="mt-1 tabular-nums text-xl font-bold text-slate-600">{conv.unverified_finding_count}</div>
        </div>
        <div>
          <div className="text-[11px] uppercase text-slate-500">SHA-256 Digest</div>
          <div className="mt-1 truncate font-mono text-xs text-slate-600" title={conv.file_sha256 || ""}>
            {conv.file_sha256 || "n/a"}
          </div>
        </div>
      </div>

      {(conv.compliance_outcome === "review_required" || conv.compliance_outcome === "indeterminate") && (
        <div className="rounded-xl border border-orange-300 bg-orange-50 p-4 text-xs text-orange-900" data-testid="outcome-explanation">
          <span className="font-semibold">
            {conv.compliance_outcome === "review_required" ? "Human review required: " : "Compliance could not be determined: "}
          </span>
          {conv.compliance_outcome === "review_required"
            ? `${conv.unverified_finding_count} finding(s) were rejected by evidence verification and are unresolved. This call is NOT confirmed compliant (${conv.verified_violation_count} verified violation(s)).`
            : "Required agent disclosures could not be verified (no agent-attributed speech) or there was no transcript text."}
          {conv.outcome_reasons.length > 0 && (
            <span className="ml-1 font-mono text-[11px]">[{conv.outcome_reasons.join(", ")}]</span>
          )}
        </div>
      )}

      {conv.last_error && (
        <div className="rounded-xl border border-red-300 bg-red-50 p-4 text-xs text-red-800">
          <span className="font-semibold">Recorded Failure: </span>
          {conv.last_error}
        </div>
      )}

      {/* Main Split: Transcript vs Verified Findings */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Transcript Panel */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-7">
          <h2 className="mb-3 text-sm font-semibold text-slate-900">Diarized Conversation Transcript</h2>
          <div className="space-y-3">
            {conv.segments.length > 0 ? (
              conv.segments.map((seg) => {
                const flagged = segmentHasViolation(seg.text);
                const isAgent = seg.speaker.toLowerCase() === "agent";
                return (
                  <div
                    key={seg.id}
                    className={`rounded-xl border p-3.5 transition ${
                      flagged
                        ? "border-rose-300 bg-rose-50/70 ring-1 ring-rose-200"
                        : isAgent
                        ? "border-slate-200 bg-slate-50/70"
                        : "border-indigo-100 bg-indigo-50/30"
                    }`}
                  >
                    <div className="mb-1.5 flex items-center justify-between text-xs">
                      <div className="flex items-center gap-2">
                        <span
                          className={`rounded px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider ${
                            isAgent ? "bg-slate-800 text-white" : "bg-indigo-100 text-indigo-800"
                          }`}
                        >
                          {seg.speaker}
                        </span>
                        {flagged && (
                          <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-rose-700">
                            <ShieldAlert className="h-3.5 w-3.5" /> Flagged Statement
                          </span>
                        )}
                      </div>
                      <span className="font-mono text-[11px] text-slate-500">
                        {formatTs(seg.start_time)} – {formatTs(seg.end_time)}
                      </span>
                    </div>
                    <p className="text-sm leading-relaxed text-slate-800">{seg.text}</p>
                  </div>
                );
              })
            ) : (
              <pre className="whitespace-pre-wrap rounded-lg bg-slate-50 p-4 font-mono text-xs text-slate-700">
                {conv.raw_transcript || "(Empty transcript)"}
              </pre>
            )}
          </div>
        </div>

        {/* Findings & Independent Verification Panel */}
        <div className="space-y-4 lg:col-span-5">
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="mb-3 text-sm font-semibold text-slate-900">
              Findings & Independent Verification ({findings.length})
            </h2>
            <div className="space-y-3">
              {findings.map((f) => (
                <div key={f.id} className="rounded-xl border border-slate-200 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs font-bold text-slate-900">
                        {f.policy_code} <span className="text-slate-400">v{f.policy_version}</span>
                      </span>
                      <SeverityBadge severity={f.severity} />
                    </div>
                    <VerificationBadge status={f.verification_status} />
                  </div>

                  <div className="mt-2 text-xs font-semibold text-slate-700">
                    {formatCategory(f.category)} · Confidence:{" "}
                    <span className="tabular-nums">{(f.confidence * 100).toFixed(0)}%</span> · Engine:{" "}
                    <span className="font-mono">{f.source_engine}</span>
                  </div>

                  <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{f.explanation}</p>

                  <blockquote className="mt-2.5 rounded-lg border-l-4 border-indigo-400 bg-slate-50 px-3 py-2 font-mono text-[11px] text-slate-700">
                    "{f.evidence_quote}"
                  </blockquote>

                  {f.verification_result && (
                    <div className="mt-2.5 flex flex-wrap gap-2 border-t border-slate-100 pt-2 text-[11px] text-slate-500">
                      <span className="inline-flex items-center gap-1">
                        {f.verification_result.evidence_matched ? (
                          <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                        ) : (
                          <XCircle className="h-3 w-3 text-rose-600" />
                        )}
                        Evidence Match
                      </span>
                      <span className="inline-flex items-center gap-1">
                        {f.verification_result.policy_ref_valid ? (
                          <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                        ) : (
                          <XCircle className="h-3 w-3 text-rose-600" />
                        )}
                        Policy Ref
                      </span>
                      <span className="inline-flex items-center gap-1">
                        {f.verification_result.timestamp_valid ? (
                          <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                        ) : (
                          <XCircle className="h-3 w-3 text-rose-600" />
                        )}
                        Timestamp
                      </span>
                      {f.verification_result.rejection_reason && (
                        <div className="w-full text-rose-600">
                          Reason: {f.verification_result.rejection_reason}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              ))}
              {findings.length === 0 && (
                <div className="rounded-lg border border-dashed border-slate-200 py-8 text-center text-xs text-slate-400">
                  No violations detected in this conversation.
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Immutable Audit Trail */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Immutable Processing & Audit History</h2>
            <p className="text-xs text-slate-500">
              Append-only event ledger recording policy bundle: <span className="font-mono">{conv.policy_version_bundle || "n/a"}</span>
            </p>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 uppercase text-slate-500">
              <tr>
                <th className="py-2 pr-4">Timestamp</th>
                <th className="py-2 pr-4">Event</th>
                <th className="py-2 pr-4">Status</th>
                <th className="py-2 pr-4">Duration</th>
                <th className="py-2 pr-4">Evaluator</th>
                <th className="py-2">Error / Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {trail.map((ev) => (
                <tr key={ev.id}>
                  <td className="py-2.5 pr-4 font-mono text-slate-500">
                    {new Date(ev.created_at).toLocaleString()}
                  </td>
                  <td className="py-2.5 pr-4 font-mono font-semibold text-slate-800">{ev.event_type}</td>
                  <td className="py-2.5 pr-4 capitalize text-slate-700">{ev.status}</td>
                  <td className="py-2.5 pr-4 tabular-nums text-slate-600">
                    {ev.duration_ms !== null ? `${ev.duration_ms.toFixed(1)} ms` : "—"}
                  </td>
                  <td className="py-2.5 pr-4 font-mono text-slate-500">{ev.evaluator_version || "—"}</td>
                  <td className="py-2.5 text-slate-600">
                    {ev.error_message ? (
                      <span className="text-rose-600">{ev.error_message}</span>
                    ) : (
                      <span className="font-mono text-[11px] text-slate-400">
                        {JSON.stringify(ev.details)}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
