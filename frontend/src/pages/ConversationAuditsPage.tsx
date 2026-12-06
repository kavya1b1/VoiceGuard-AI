import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ChevronLeft, ChevronRight, Plus, Search } from "lucide-react";
import { IngestModal } from "../components/IngestModal";
import {
  ErrorBanner,
  LoadingPanel,
  OutcomeBadge,
  RiskScoreBar,
  SeverityBadge,
} from "../components/StatusBadges";
import { apiClient } from "../services/apiClient";
import type { PaginatedConversations } from "../types/api";

export function ConversationAuditsPage() {
  const navigate = useNavigate();
  const [data, setData] = useState<PaginatedConversations | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [ingestOpen, setIngestOpen] = useState(false);

  const [search, setSearch] = useState("");
  const [severity, setSeverity] = useState("");
  const [category, setCategory] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [page, setPage] = useState(1);

  const fetchList = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.listConversations({
        page,
        page_size: 15,
        search: search || undefined,
        severity: severity || undefined,
        category: category || undefined,
        status: statusFilter || undefined,
        date_from: dateFrom ? `${dateFrom}T00:00:00Z` : undefined,
      });
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load conversations.");
    } finally {
      setLoading(false);
    }
  }, [page, search, severity, category, statusFilter, dateFrom]);

  useEffect(() => {
    fetchList();
  }, [fetchList]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Conversation Audits</h1>
          <p className="text-sm text-slate-500">
            Search, filter, and inspect audited voice interactions across agents and policy versions.
          </p>
        </div>
        <button
          onClick={() => setIngestOpen(true)}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700"
        >
          <Plus className="h-4 w-4" />
          Ingest Call / Audio
        </button>
      </div>

      {/* Filter Bar */}
      <div className="grid grid-cols-1 gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:grid-cols-2 lg:grid-cols-5">
        <div className="relative">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            placeholder="Search call ID or transcript..."
            value={search}
            onChange={(e) => {
              setPage(1);
              setSearch(e.target.value);
            }}
            className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-indigo-500 focus:outline-none"
          />
        </div>

        <select
          value={severity}
          onChange={(e) => {
            setPage(1);
            setSeverity(e.target.value);
          }}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
        >
          <option value="">All Severities</option>
          <option value="critical">Critical</option>
          <option value="high">High</option>
          <option value="medium">Medium</option>
          <option value="low">Low</option>
        </select>

        <select
          value={category}
          onChange={(e) => {
            setPage(1);
            setCategory(e.target.value);
          }}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
        >
          <option value="">All Categories</option>
          <option value="financial_guarantee">Financial Guarantee</option>
          <option value="unauthorized_promise">Unauthorized Promise</option>
          <option value="sensitive_pii_request">Sensitive PII Request</option>
          <option value="confidential_disclosure">Confidential Disclosure</option>
          <option value="misleading_claim">Misleading Claim</option>
          <option value="abusive_language">Abusive Language</option>
          <option value="missing_disclosure">Missing Disclosure</option>
          <option value="policy_bypass_attempt">Policy Bypass Attempt</option>
        </select>

        <select
          value={statusFilter}
          onChange={(e) => {
            setPage(1);
            setStatusFilter(e.target.value);
          }}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
        >
          <option value="">All Audit Statuses</option>
          <option value="completed">Completed</option>
          <option value="failed">Failed</option>
          <option value="incomplete">Incomplete</option>
          <option value="pending">Pending</option>
        </select>

        <input
          type="date"
          value={dateFrom}
          onChange={(e) => {
            setPage(1);
            setDateFrom(e.target.value);
          }}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
        />
      </div>

      {error && <ErrorBanner message={error} onRetry={fetchList} />}

      {loading ? (
        <LoadingPanel label="Fetching audited conversations..." />
      ) : (
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3 font-medium">Call ID</th>
                  <th className="px-4 py-3 font-medium">Agent ID</th>
                  <th className="px-4 py-3 font-medium">Audit Status</th>
                  <th className="px-4 py-3 font-medium">Outcome</th>
                  <th className="px-4 py-3 font-medium">Severity</th>
                  <th className="px-4 py-3 font-medium">Risk Score</th>
                  <th className="px-4 py-3 font-medium">Violations</th>
                  <th className="px-4 py-3 font-medium">Created</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data?.items.map((c) => (
                  <tr
                    key={c.id}
                    onClick={() => navigate(`/conversations/${c.id}`)}
                    className="cursor-pointer transition hover:bg-slate-50"
                  >
                    <td className="px-4 py-3">
                      <div className="font-mono text-xs font-semibold text-indigo-600">
                        {c.external_call_id || c.id.slice(0, 8)}
                      </div>
                      {c.is_synthetic && (
                        <span className="mt-0.5 inline-block rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
                          Synthetic Demo
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-700">{c.external_agent_id || "default"}</td>
                    <td className="px-4 py-3 text-xs font-medium capitalize text-slate-700">{c.audit_status}</td>
                    <td className="px-4 py-3">
                      <OutcomeBadge outcome={c.compliance_outcome} />
                    </td>
                    <td className="px-4 py-3">
                      <SeverityBadge severity={c.highest_severity} />
                    </td>
                    <td className="px-4 py-3">
                      <RiskScoreBar score={c.risk_score} />
                    </td>
                    <td className="px-4 py-3 tabular-nums text-xs font-semibold text-slate-800">
                      {c.verified_violation_count}
                      {c.unverified_finding_count > 0 && (
                        <span className="ml-1 text-[11px] font-normal text-slate-400">
                          ({c.unverified_finding_count} rejected)
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-500">
                      {new Date(c.created_at).toLocaleString()}
                    </td>
                  </tr>
                ))}
                {data?.items.length === 0 && (
                  <tr>
                    <td colSpan={8} className="py-12 text-center text-sm text-slate-400">
                      No conversations match the current filters.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>

          {data && (
            <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-4 py-3 text-xs text-slate-600">
              <span>
                Showing page <span className="font-semibold">{data.page}</span> of{" "}
                <span className="font-semibold">{data.total_pages}</span> ({data.total} total records)
              </span>
              <div className="flex gap-2">
                <button
                  disabled={page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 hover:bg-slate-100 disabled:opacity-40"
                >
                  <ChevronLeft className="h-3.5 w-3.5" /> Prev
                </button>
                <button
                  disabled={page >= data.total_pages}
                  onClick={() => setPage((p) => p + 1)}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 hover:bg-slate-100 disabled:opacity-40"
                >
                  Next <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      <IngestModal
        open={ingestOpen}
        onClose={() => setIngestOpen(false)}
        onSuccess={(id) => {
          setIngestOpen(false);
          navigate(`/conversations/${id}`);
        }}
      />
    </div>
  );
}
