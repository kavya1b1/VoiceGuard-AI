import { useCallback, useEffect, useState } from "react";
import { Activity, CheckCircle2, Cpu, Database, RefreshCw, Server, XCircle } from "lucide-react";
import { ErrorBanner, LoadingPanel } from "../components/StatusBadges";
import { apiClient } from "../services/apiClient";
import type { SystemHealth, SystemMetrics } from "../types/api";

export function SystemHealthPage() {
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [metrics, setMetrics] = useState<SystemMetrics | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [h, m] = await Promise.all([apiClient.getSystemHealth(), apiClient.getSystemMetrics()]);
      setHealth(h);
      setMetrics(m);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load system telemetry.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  if (loading) return <LoadingPanel label="Probing API, Database, Redis, and Workers..." />;
  if (error || !health || !metrics) return <ErrorBanner message={error || "Unavailable"} onRetry={loadData} />;

  const iconFor = (name: string) => {
    if (name === "database") return Database;
    if (name === "redis") return Server;
    if (name === "workers") return Cpu;
    return Activity;
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">System Health & Worker Telemetry</h1>
          <p className="text-sm text-slate-500">
            Environment: <span className="font-mono font-medium">{health.environment}</span> · Overall Status:{" "}
            <span className="font-semibold uppercase text-indigo-700">{health.status}</span>
          </p>
        </div>
        <button
          onClick={loadData}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Refresh Probes
        </button>
      </div>

      {/* Component Probe Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {health.components.map((comp) => {
          const Icon = iconFor(comp.name);
          const ok = comp.status === "healthy";
          return (
            <div key={comp.name} className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Icon className="h-5 w-5 text-slate-600" />
                  <span className="text-sm font-semibold uppercase tracking-wide text-slate-800">{comp.name}</span>
                </div>
                {ok ? (
                  <CheckCircle2 className="h-5 w-5 text-emerald-500" />
                ) : (
                  <XCircle className="h-5 w-5 text-amber-500" />
                )}
              </div>
              <div className="mt-3 text-xs font-semibold capitalize text-slate-700">Status: {comp.status}</div>
              <div className="mt-1 text-xs text-slate-500">{comp.details || "—"}</div>
              {comp.latency_ms !== null && (
                <div className="mt-2 font-mono text-[11px] text-slate-400">Probe: {comp.latency_ms} ms</div>
              )}
            </div>
          );
        })}
      </div>

      {/* Queue, Throughput & Stage Latency */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="mb-4 text-sm font-semibold text-slate-900">Worker Queue & Job State</h2>
          <div className="grid grid-cols-3 gap-4 text-center">
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="text-[11px] uppercase text-slate-500">Queue Depth</div>
              <div className="mt-1 tabular-nums text-xl font-bold text-slate-900">{health.queue_depth}</div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="text-[11px] uppercase text-slate-500">Completed Jobs</div>
              <div className="mt-1 tabular-nums text-xl font-bold text-emerald-600">{metrics.completed_jobs}</div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="text-[11px] uppercase text-slate-500">Failed / DLQ</div>
              <div className="mt-1 tabular-nums text-xl font-bold text-rose-600">
                {metrics.failed_jobs + metrics.dead_letter_jobs}
              </div>
            </div>
          </div>
          <div className="mt-4 space-y-2 text-xs text-slate-600">
            <div className="flex justify-between border-b border-slate-100 py-1.5">
              <span>AI Evaluation Provider</span>
              <span className="font-mono font-semibold text-slate-800">{metrics.provider_status.ai_provider}</span>
            </div>
            <div className="flex justify-between border-b border-slate-100 py-1.5">
              <span>Evaluator Model</span>
              <span className="font-mono font-semibold text-slate-800">{metrics.provider_status.llm_model}</span>
            </div>
            <div className="flex justify-between border-b border-slate-100 py-1.5">
              <span>Speech-to-Text Provider</span>
              <span className="font-mono font-semibold text-slate-800">
                {health.whisper_provider}
                {health.stt_simulated && <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">SIMULATED</span>}
              </span>
            </div>
            {health.evaluator_is_demo && (
              <div className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-[11px] text-amber-900" data-testid="demo-evaluator-warning">
                The AI evaluator is a demo heuristic (hand-written rules, uncalibrated confidence). It is not a
                production-grade model; findings are advisory and unresolved ones require human review.
              </div>
            )}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="mb-4 text-sm font-semibold text-slate-900">Average Stage Latency Breakdown</h2>
          <div className="space-y-3 text-xs">
            {[
              { label: "End-to-End Pipeline", val: metrics.avg_total_ms, color: "bg-indigo-600" },
              { label: "Deterministic Policy Engine", val: metrics.avg_policy_ms, color: "bg-sky-500" },
              { label: "Contextual AI Evaluator", val: metrics.avg_ai_ms, color: "bg-violet-500" },
              { label: "Independent Verification Engine", val: metrics.avg_verification_ms, color: "bg-emerald-500" },
            ].map((row) => {
              const pct = metrics.avg_total_ms > 0 ? Math.min(100, (row.val / metrics.avg_total_ms) * 100) : 0;
              return (
                <div key={row.label}>
                  <div className="mb-1 flex justify-between font-medium text-slate-700">
                    <span>{row.label}</span>
                    <span className="tabular-nums font-mono">{row.val.toFixed(2)} ms</span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                    <div className={`h-full rounded-full ${row.color}`} style={{ width: `${pct}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
          <div className="mt-5 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
            Recent Throughput (last 60s):{" "}
            <span className="font-mono font-semibold text-slate-900">{metrics.throughput_per_minute} calls/min</span>
          </div>
        </div>
      </div>
    </div>
  );
}
