import React, { useEffect, useState } from "react";
import { Lock, ShieldCheck } from "lucide-react";
import { useAuth } from "../hooks/useAuth";
import { apiClient } from "../services/apiClient";

export function LoginPage() {
  const { login } = useAuth();
  // Credentials are NEVER pre-filled by default: demo values appear only if the backend reports
  // a non-production environment (GET /system/public-config -> show_demo_credentials).
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [tenantSlug, setTenantSlug] = useState("");
  const [showDemo, setShowDemo] = useState(false);

  useEffect(() => {
    apiClient
      .getPublicConfig()
      .then((cfg) => {
        if (cfg.show_demo_credentials) {
          setShowDemo(true);
          setEmail((v) => v || "admin@voiceguard.ai");
          setPassword((v) => v || "VoiceGuard@2026");
          setTenantSlug((v) => v || "yubi-finserv");
        }
      })
      .catch(() => setShowDemo(false));
  }, []);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      await login(email, password, tenantSlug);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-950 px-4">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900 p-8 shadow-2xl">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-lg shadow-indigo-600/30">
            <ShieldCheck className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-xl font-bold text-white">VoiceGuard AI</h1>
            <p className="text-xs text-slate-400">Autonomous Voice Agent Safety & Invariant Platform</p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-slate-300">Tenant Workspace</label>
            <input
              type="text"
              required
              value={tenantSlug}
              onChange={(e) => setTenantSlug(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-sm text-white focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-300">Email Address</label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-sm text-white focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-300">Password</label>
            <input
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-sm text-white focus:border-indigo-500 focus:outline-none"
            />
          </div>

          {error && <div className="rounded-lg bg-rose-950/70 px-3 py-2 text-xs text-rose-300 ring-1 ring-rose-500/40">{error}</div>}

          <button
            type="submit"
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-lg shadow-indigo-600/25 transition hover:bg-indigo-500 disabled:opacity-50"
          >
            <Lock className="h-4 w-4" />
            {loading ? "Signing in..." : "Sign In to Control Plane"}
          </button>
        </form>

        {showDemo && (
        <div className="mt-6 rounded-xl border border-slate-800 bg-slate-950/70 p-3.5 text-xs text-slate-400">
          <div className="font-semibold text-slate-300">Demo Workspace Credentials (development only)</div>
          <div className="mt-1 font-mono text-[11px] text-slate-400">
            Tenant: <span className="text-slate-200">yubi-finserv</span> · Admin:{" "}
            <span className="text-slate-200">admin@voiceguard.ai</span> /{" "}
            <span className="text-slate-200">VoiceGuard@2026</span>
          </div>
        </div>
        )}
      </div>
    </div>
  );
}
