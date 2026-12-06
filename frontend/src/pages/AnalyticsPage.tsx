import { useCallback, useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ErrorBanner, formatCategory, LoadingPanel, SeverityBadge } from "../components/StatusBadges";
import { apiClient } from "../services/apiClient";
import type { AnalyticsOverview, AnalyticsViolations } from "../types/api";

export function AnalyticsPage() {
  const [overview, setOverview] = useState<AnalyticsOverview | null>(null);
  const [violations, setViolations] = useState<AnalyticsViolations | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [ov, viol] = await Promise.all([
        apiClient.getAnalyticsOverview(),
        apiClient.getAnalyticsViolations(),
      ]);
      setOverview(ov);
      setViolations(viol);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load analytics.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  if (loading) return <LoadingPanel label="Computing empirical analytics..." />;
  if (error || !overview || !violations) {
    return <ErrorBanner message={error || "Unavailable"} onRetry={loadData} />;
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">Compliance & Latency Analytics</h1>
        <p className="text-sm text-slate-500">
          Compliance rate = compliant ÷ all completed audits (completed audits that need review count against it).
          Failed, pending and incomplete audits are excluded ({violations.failure_count} failed ·{" "}
          {violations.indeterminate_count} indeterminate · {violations.review_required_count} review required).
          {overview.window_start && (
            <> Window: {new Date(overview.window_start).toLocaleDateString()} – {new Date(overview.window_end || "").toLocaleDateString()}.</>
          )}
        </p>
      </div>

      {/* Latency Percentiles + Compliance Rate Banner */}
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-5">
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs uppercase text-slate-500">Compliance Rate</div>
          <div className="mt-1 tabular-nums text-2xl font-bold text-emerald-600">
            {overview.compliance_rate_pct}%
          </div>
        </div>
        {Object.entries(violations.latency_percentiles).map(([k, v]) => (
          <div key={k} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="text-xs uppercase text-slate-500">Latency {k.toUpperCase()}</div>
            <div className="mt-1 tabular-nums text-2xl font-bold text-slate-900">{v.toFixed(1)} ms</div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Compliance & Violation Trend */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="mb-4 text-sm font-semibold text-slate-900">Compliance & Violation Trends</h2>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={overview.daily_trends}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="date" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Line type="monotone" dataKey="compliant" stroke="#10b981" strokeWidth={2} name="Compliant" />
                <Line type="monotone" dataKey="flagged" stroke="#e11d48" strokeWidth={2} name="Flagged" />
                <Line type="monotone" dataKey="failed" stroke="#f59e0b" strokeWidth={2} name="Failed" />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Risk Distribution */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="mb-4 text-sm font-semibold text-slate-900">Risk Index Distribution (0–100)</h2>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={violations.risk_distribution}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="bucket" tick={{ fontSize: 12 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="count" fill="#4f46e5" radius={[6, 6, 0, 0]} name="Conversations" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Policy Performance Table */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h2 className="mb-3 text-sm font-semibold text-slate-900">Policy Trigger & Verification Performance</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
              <tr>
                <th className="py-2.5 pr-4">Policy Code</th>
                <th className="py-2.5 pr-4">Policy Name</th>
                <th className="py-2.5 pr-4">Category</th>
                <th className="py-2.5 pr-4">Severity</th>
                <th className="py-2.5 pr-4">Total Triggers</th>
                <th className="py-2.5 pr-4">Verified</th>
                <th className="py-2.5">Rejected (Unverified)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {violations.policy_performance.map((p) => (
                <tr key={p.policy_code}>
                  <td className="py-2.5 pr-4 font-mono text-xs font-semibold text-indigo-700">{p.policy_code}</td>
                  <td className="py-2.5 pr-4 text-xs font-medium text-slate-800">{p.policy_name}</td>
                  <td className="py-2.5 pr-4 text-xs text-slate-600">{formatCategory(p.category)}</td>
                  <td className="py-2.5 pr-4">
                    <SeverityBadge severity={p.severity} />
                  </td>
                  <td className="py-2.5 pr-4 tabular-nums text-xs font-semibold">{p.total_triggers}</td>
                  <td className="py-2.5 pr-4 tabular-nums text-xs font-semibold text-emerald-700">
                    {p.verified_triggers}
                  </td>
                  <td className="py-2.5 tabular-nums text-xs text-rose-600">{p.rejected_triggers}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
