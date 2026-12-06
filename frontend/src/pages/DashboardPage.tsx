import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertOctagon,
  CheckCircle2,
  Clock,
  FileWarning,
  PhoneCall,
  Plus,
  ShieldAlert,
} from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { IngestModal } from "../components/IngestModal";
import {
  ErrorBanner,
  formatCategory,
  LoadingPanel,
  OutcomeBadge,
  RiskScoreBar,
  SeverityBadge,
} from "../components/StatusBadges";
import { apiClient } from "../services/apiClient";
import type { AnalyticsOverview, ConversationSummary } from "../types/api";

const SEVERITY_COLORS: Record<string, string> = {
  critical: "#dc2626",
  high: "#ea580c",
  medium: "#d97706",
  low: "#0284c7",
};

export function DashboardPage() {
  const navigate = useNavigate();
  const [overview, setOverview] = useState<AnalyticsOverview | null>(null);
  const [highRisk, setHighRisk] = useState<ConversationSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [ingestOpen, setIngestOpen] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [ov, convs] = await Promise.all([
        apiClient.getAnalyticsOverview(),
        apiClient.listConversations({ page: 1, page_size: 8, outcome: "flagged" }),
      ]);
      setOverview(ov);
      setHighRisk(convs.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load dashboard.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  if (loading) return <LoadingPanel label="Loading compliance telemetry..." />;
  if (error || !overview) return <ErrorBanner message={error || "Unavailable"} onRetry={loadData} />;

  const kpis = [
    {
      label: "Total Calls Audited",
      value: overview.total_conversations.toLocaleString(),
      sub: `${overview.completed_conversations} completed`,
      icon: PhoneCall,
      accent: "text-indigo-600 bg-indigo-50",
    },
    {
      label: "Compliant Calls",
      value: overview.compliant_conversations.toLocaleString(),
      sub: `${overview.compliance_rate_pct}% verified compliance rate`,
      icon: CheckCircle2,
      accent: "text-emerald-600 bg-emerald-50",
    },
    {
      label: "Flagged Conversations",
      value: overview.flagged_conversations.toLocaleString(),
      sub: `Avg risk index ${overview.avg_risk_score}/100 · ${overview.review_required_conversations} need review`,
      icon: ShieldAlert,
      accent: "text-rose-600 bg-rose-50",
    },
    {
      label: "Critical Violations",
      value: overview.critical_violations.toLocaleString(),
      sub: "Verified high-severity breaches",
      icon: AlertOctagon,
      accent: "text-red-600 bg-red-50",
    },
    {
      label: "Processing Failures",
      value: overview.processing_failures.toLocaleString(),
      sub: `${overview.pending_or_incomplete} pending / incomplete`,
      icon: FileWarning,
      accent: "text-amber-600 bg-amber-50",
    },
    {
      label: "Avg Audit Latency",
      value: `${overview.avg_latency_ms.toFixed(1)} ms`,
      sub: `P95 ${overview.p95_latency_ms.toFixed(1)} ms · P99 ${overview.p99_latency_ms.toFixed(1)} ms`,
      icon: Clock,
      accent: "text-sky-600 bg-sky-50",
    },
  ];

  const categoryChartData = overview.category_distribution.map((c) => ({
    name: formatCategory(c.category),
    verified: c.verified_count,
  }));

  const sevData = overview.severity_distribution.filter((s) => s.count > 0);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Compliance Operations Overview</h1>
          <p className="text-sm text-slate-500">
            Real-time audit invariants, verified violations, and processing latency across autonomous voice agents.
          </p>
        </div>
        <button
          onClick={() => setIngestOpen(true)}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700"
        >
          <Plus className="h-4 w-4" />
          New Audit / Upload
        </button>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {kpis.map((k) => {
          const Icon = k.icon;
          return (
            <div
              key={k.label}
              className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm transition hover:shadow"
            >
              <div className="flex items-start justify-between">
                <div>
                  <div className="text-xs font-medium uppercase tracking-wider text-slate-500">{k.label}</div>
                  <div className="mt-2 tabular-nums text-2xl font-bold text-slate-900">{k.value}</div>
                  <div className="mt-1 text-xs text-slate-500">{k.sub}</div>
                </div>
                <div className={`rounded-xl p-2.5 ${k.accent}`}>
                  <Icon className="h-5 w-5" />
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Charts Row */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-2">
          <div className="mb-4">
            <h2 className="text-sm font-semibold text-slate-900">Daily Audit Volume & Outcomes</h2>
            <p className="text-xs text-slate-500">Compliant vs Flagged vs Failed conversations by ingestion date</p>
          </div>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={overview.daily_trends}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="date" tick={{ fontSize: 11, fill: "#64748b" }} />
                <YAxis tick={{ fontSize: 11, fill: "#64748b" }} />
                <Tooltip />
                <Area type="monotone" dataKey="compliant" stackId="1" stroke="#10b981" fill="#a7f3d0" name="Compliant" />
                <Area type="monotone" dataKey="flagged" stackId="1" stroke="#e11d48" fill="#fecdd3" name="Flagged" />
                <Area type="monotone" dataKey="failed" stackId="1" stroke="#f59e0b" fill="#fde68a" name="Failed" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="mb-4">
            <h2 className="text-sm font-semibold text-slate-900">Severity Distribution</h2>
            <p className="text-xs text-slate-500">Verified findings by severity tier</p>
          </div>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie data={sevData} dataKey="count" nameKey="severity" innerRadius={50} outerRadius={80} paddingAngle={3}>
                  {sevData.map((entry) => (
                    <Cell key={entry.severity} fill={SEVERITY_COLORS[entry.severity] || "#64748b"} />
                  ))}
                </Pie>
                <Tooltip />
              </PieChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-2 flex flex-wrap justify-center gap-3 text-xs">
            {sevData.map((s) => (
              <div key={s.severity} className="flex items-center gap-1.5 capitalize text-slate-600">
                <span
                  className="h-2.5 w-2.5 rounded-full"
                  style={{ backgroundColor: SEVERITY_COLORS[s.severity] || "#64748b" }}
                />
                {s.severity}: <span className="font-semibold text-slate-900">{s.count}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Violation Categories + High-Risk Table */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-2">
          <h2 className="text-sm font-semibold text-slate-900">Verified Violation Categories</h2>
          <p className="mb-4 text-xs text-slate-500">Only evidence-verified findings are counted</p>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={categoryChartData} layout="vertical" margin={{ left: 20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis type="number" tick={{ fontSize: 11 }} />
                <YAxis type="category" dataKey="name" width={135} tick={{ fontSize: 11, fill: "#475569" }} />
                <Tooltip />
                <Bar dataKey="verified" fill="#4f46e5" radius={[0, 4, 4, 0]} name="Verified Violations" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-3">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">Recent High-Risk Conversations</h2>
              <p className="text-xs text-slate-500">Click any conversation to inspect transcript highlights & verification</p>
            </div>
            <Link to="/conversations" className="text-xs font-semibold text-indigo-600 hover:text-indigo-700">
              View All →
            </Link>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="pb-2.5 font-medium">Call ID</th>
                  <th className="pb-2.5 font-medium">Agent</th>
                  <th className="pb-2.5 font-medium">Severity</th>
                  <th className="pb-2.5 font-medium">Risk Index</th>
                  <th className="pb-2.5 font-medium">Outcome</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {highRisk.map((c) => (
                  <tr
                    key={c.id}
                    onClick={() => navigate(`/conversations/${c.id}`)}
                    className="cursor-pointer transition hover:bg-slate-50"
                  >
                    <td className="py-2.5 font-mono text-xs font-semibold text-indigo-600">
                      {c.external_call_id || c.id.slice(0, 8)}
                    </td>
                    <td className="py-2.5 text-xs text-slate-600">{c.external_agent_id || "default"}</td>
                    <td className="py-2.5">
                      <SeverityBadge severity={c.highest_severity} />
                    </td>
                    <td className="py-2.5">
                      <RiskScoreBar score={c.risk_score} />
                    </td>
                    <td className="py-2.5">
                      <OutcomeBadge outcome={c.compliance_outcome} />
                    </td>
                  </tr>
                ))}
                {highRisk.length === 0 && (
                  <tr>
                    <td colSpan={5} className="py-8 text-center text-xs text-slate-400">
                      No flagged conversations found.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>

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
