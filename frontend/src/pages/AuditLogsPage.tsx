import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import { ErrorBanner, LoadingPanel } from "../components/StatusBadges";
import { apiClient } from "../services/apiClient";
import type { PaginatedAuditEvents } from "../types/api";

export function AuditLogsPage() {
  const [data, setData] = useState<PaginatedAuditEvents | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [eventType, setEventType] = useState("");
  const [page, setPage] = useState(1);

  const loadLogs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(
        await apiClient.listAuditLogs({
          page,
          page_size: 25,
          search: search || undefined,
          event_type: eventType || undefined,
        })
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load audit logs.");
    } finally {
      setLoading(false);
    }
  }, [page, search, eventType]);

  useEffect(() => {
    loadLogs();
  }, [loadLogs]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">Immutable Audit Logs</h1>
        <p className="text-sm text-slate-500">
          Append-only compliance ledger recording ingestion, verification, policy bundles, retries, and failures.
        </p>
      </div>

      <div className="flex flex-wrap gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="relative min-w-[240px] flex-1">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            placeholder="Search event, policy bundle, or error message..."
            value={search}
            onChange={(e) => {
              setPage(1);
              setSearch(e.target.value);
            }}
            className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-indigo-500 focus:outline-none"
          />
        </div>
        <select
          value={eventType}
          onChange={(e) => {
            setPage(1);
            setEventType(e.target.value);
          }}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
        >
          <option value="">All Event Types</option>
          <option value="CONVERSATION_INGESTED">CONVERSATION_INGESTED</option>
          <option value="AUDIT_STARTED">AUDIT_STARTED</option>
          <option value="VERIFICATION_COMPLETED">VERIFICATION_COMPLETED</option>
          <option value="AUDIT_FINALIZED">AUDIT_FINALIZED</option>
          <option value="AI_EVALUATION_FAILED">AI_EVALUATION_FAILED</option>
          <option value="JOB_DEAD_LETTERED">JOB_DEAD_LETTERED</option>
        </select>
      </div>

      {error && <ErrorBanner message={error} onRetry={loadLogs} />}

      {loading ? (
        <LoadingPanel label="Querying immutable audit ledger..." />
      ) : (
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Timestamp</th>
                  <th className="px-4 py-3">Event Type</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Conversation</th>
                  <th className="px-4 py-3">Policy Version Bundle</th>
                  <th className="px-4 py-3">Duration</th>
                  <th className="px-4 py-3">Error / Notes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data?.items.map((ev) => (
                  <tr key={ev.id} className="hover:bg-slate-50">
                    <td className="px-4 py-2.5 font-mono text-slate-500">
                      {new Date(ev.created_at).toLocaleString()}
                    </td>
                    <td className="px-4 py-2.5 font-mono font-semibold text-slate-900">{ev.event_type}</td>
                    <td className="px-4 py-2.5 capitalize text-slate-700">{ev.status}</td>
                    <td className="px-4 py-2.5">
                      <Link
                        to={`/conversations/${ev.conversation_id}`}
                        className="font-mono text-indigo-600 hover:underline"
                      >
                        {ev.conversation_id.slice(0, 8)}...
                      </Link>
                    </td>
                    <td className="max-w-[220px] truncate px-4 py-2.5 font-mono text-[11px] text-slate-500">
                      {ev.policy_version_bundle || "—"}
                    </td>
                    <td className="px-4 py-2.5 tabular-nums text-slate-600">
                      {ev.duration_ms !== null ? `${ev.duration_ms.toFixed(1)} ms` : "—"}
                    </td>
                    <td className="px-4 py-2.5 text-rose-600">{ev.error_message || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {data && (
            <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-4 py-3 text-xs text-slate-600">
              <span>
                Page {data.page} of {data.total_pages} ({data.total} immutable events)
              </span>
              <div className="flex gap-2">
                <button
                  disabled={page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 disabled:opacity-40"
                >
                  <ChevronLeft className="h-3.5 w-3.5" /> Prev
                </button>
                <button
                  disabled={page >= data.total_pages}
                  onClick={() => setPage((p) => p + 1)}
                  className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 disabled:opacity-40"
                >
                  Next <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
