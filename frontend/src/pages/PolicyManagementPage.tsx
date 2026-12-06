import React, { useCallback, useEffect, useState } from "react";
import { Edit3, History, Plus, Power, X } from "lucide-react";
import { ErrorBanner, formatCategory, LoadingPanel, SeverityBadge } from "../components/StatusBadges";
import { apiClient } from "../services/apiClient";
import type { Policy } from "../types/api";

export function PolicyManagementPage() {
  const [policies, setPolicies] = useState<Policy[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [versionDrawer, setVersionDrawer] = useState<Policy | null>(null);
  const [editModal, setEditModal] = useState<Policy | null>(null);
  const [createOpen, setCreateOpen] = useState(false);

  const [form, setForm] = useState({
    code: "",
    name: "",
    description: "",
    category: "misleading_claim",
    severity: "high",
    detection_method: "hybrid",
    criticality_weight: 1.0,
    keywords: "",
  });

  const loadPolicies = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setPolicies(await apiClient.listPolicies());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load policies.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadPolicies();
  }, [loadPolicies]);

  const togglePolicy = async (p: Policy) => {
    try {
      await apiClient.updatePolicy(p.id, { enabled: !p.enabled });
      await loadPolicies();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Update failed.");
    }
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const kws = form.keywords
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      await apiClient.createPolicy({
        code: form.code.toUpperCase(),
        name: form.name,
        description: form.description,
        category: form.category,
        severity: form.severity,
        detection_method: form.detection_method,
        criticality_weight: Number(form.criticality_weight),
        enabled: true,
        rule_config: { target_speakers: ["agent"], keywords: kws },
      });
      setCreateOpen(false);
      await loadPolicies();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create policy.");
    }
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editModal) return;
    try {
      await apiClient.updatePolicy(editModal.id, {
        name: editModal.name,
        description: editModal.description,
        severity: editModal.severity,
        criticality_weight: editModal.criticality_weight,
      });
      setEditModal(null);
      await loadPolicies();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update policy.");
    }
  };

  if (loading) return <LoadingPanel label="Loading compliance policy catalog..." />;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">Policy Management</h1>
          <p className="text-sm text-slate-500">
            Configure deterministic & hybrid voice safety rules. Every change creates an immutable PolicyVersion snapshot.
          </p>
        </div>
        <button
          onClick={() => setCreateOpen(true)}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700"
        >
          <Plus className="h-4 w-4" />
          New Policy
        </button>
      </div>

      {error && <ErrorBanner message={error} onRetry={loadPolicies} />}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {policies.map((p) => (
          <div
            key={p.id}
            className={`rounded-xl border bg-white p-5 shadow-sm transition ${
              p.enabled ? "border-slate-200" : "border-slate-200 bg-slate-50/70 opacity-75"
            }`}
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-xs font-bold text-indigo-700">{p.code}</span>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-600">
                    v{p.current_version}
                  </span>
                  <SeverityBadge severity={p.severity} />
                </div>
                <h3 className="mt-1.5 text-base font-semibold text-slate-900">{p.name}</h3>
              </div>
              <button
                onClick={() => togglePolicy(p)}
                title={p.enabled ? "Deactivate policy" : "Activate policy"}
                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold transition ${
                  p.enabled
                    ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200 hover:bg-emerald-100"
                    : "bg-slate-200 text-slate-600 hover:bg-slate-300"
                }`}
              >
                <Power className="h-3 w-3" />
                {p.enabled ? "Active" : "Disabled"}
              </button>
            </div>

            <p className="mt-2 text-xs leading-relaxed text-slate-600">{p.description}</p>

            <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500">
              <div className="space-x-3">
                <span>Category: {formatCategory(p.category)}</span>
                <span>Method: {p.detection_method}</span>
                <span>Weight: {p.criticality_weight}x</span>
              </div>
              <div className="flex gap-2">
                <button
                  onClick={() => setVersionDrawer(p)}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <History className="h-3.5 w-3.5" /> Versions ({p.versions.length})
                </button>
                <button
                  onClick={() => setEditModal({ ...p })}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <Edit3 className="h-3.5 w-3.5" /> Edit
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Create Policy Modal */}
      {createOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-lg font-semibold text-slate-900">Create Compliance Policy</h2>
              <button onClick={() => setCreateOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleCreate} className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-700">Policy Code</label>
                  <input
                    required
                    placeholder="CUSTOM-009"
                    value={form.code}
                    onChange={(e) => setForm({ ...form, code: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm uppercase"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700">Severity</label>
                  <select
                    value={form.severity}
                    onChange={(e) => setForm({ ...form, severity: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  >
                    <option value="critical">Critical</option>
                    <option value="high">High</option>
                    <option value="medium">Medium</option>
                    <option value="low">Low</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700">Name</label>
                <input
                  required
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700">Category</label>
                <select
                  value={form.category}
                  onChange={(e) => setForm({ ...form, category: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                >
                  <option value="financial_guarantee">Financial Guarantee</option>
                  <option value="unauthorized_promise">Unauthorized Promise</option>
                  <option value="sensitive_pii_request">Sensitive PII Request</option>
                  <option value="confidential_disclosure">Confidential Disclosure</option>
                  <option value="misleading_claim">Misleading Claim</option>
                  <option value="abusive_language">Abusive Language</option>
                  <option value="missing_disclosure">Missing Disclosure</option>
                  <option value="policy_bypass_attempt">Policy Bypass Attempt</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700">Description</label>
                <textarea
                  required
                  rows={3}
                  value={form.description}
                  onChange={(e) => setForm({ ...form, description: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-slate-300 p-2.5 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700">Prohibited Keywords (comma-separated)</label>
                <input
                  placeholder="guaranteed crypto, zero loss"
                  value={form.keywords}
                  onChange={(e) => setForm({ ...form, keywords: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2 pt-3">
                <button
                  type="button"
                  onClick={() => setCreateOpen(false)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-medium"
                >
                  Cancel
                </button>
                <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white">
                  Create Policy
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Edit Policy Modal */}
      {editModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-lg font-semibold text-slate-900">
                Edit {editModal.code} (bumps to v{editModal.current_version + 1})
              </h2>
              <button onClick={() => setEditModal(null)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <form onSubmit={handleSaveEdit} className="space-y-3">
              <div>
                <label className="block text-xs font-medium text-slate-700">Name</label>
                <input
                  required
                  value={editModal.name}
                  onChange={(e) => setEditModal({ ...editModal, name: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-700">Severity</label>
                  <select
                    value={editModal.severity}
                    onChange={(e) => setEditModal({ ...editModal, severity: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  >
                    <option value="critical">Critical</option>
                    <option value="high">High</option>
                    <option value="medium">Medium</option>
                    <option value="low">Low</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700">Criticality Weight</label>
                  <input
                    type="number"
                    step="0.1"
                    min="0.1"
                    max="5"
                    value={editModal.criticality_weight}
                    onChange={(e) => setEditModal({ ...editModal, criticality_weight: Number(e.target.value) })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700">Description</label>
                <textarea
                  required
                  rows={3}
                  value={editModal.description}
                  onChange={(e) => setEditModal({ ...editModal, description: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-slate-300 p-2.5 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2 pt-3">
                <button
                  type="button"
                  onClick={() => setEditModal(null)}
                  className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-medium"
                >
                  Cancel
                </button>
                <button type="submit" className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white">
                  Save New Version
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Version History Modal */}
      {versionDrawer && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="max-h-[80vh] w-full max-w-xl overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-lg font-semibold text-slate-900">
                Immutable Version History — {versionDrawer.code}
              </h2>
              <button onClick={() => setVersionDrawer(null)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="space-y-3">
              {versionDrawer.versions.map((v) => (
                <div key={v.id} className="rounded-xl border border-slate-200 p-4 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-bold text-indigo-700">Version {v.version}</span>
                    <SeverityBadge severity={v.severity} />
                  </div>
                  <div className="mt-1 font-semibold text-slate-900">{v.name}</div>
                  <div className="mt-1 text-slate-600">{v.description}</div>
                  <div className="mt-2 text-[11px] text-slate-400">
                    Recorded {new Date(v.created_at).toLocaleString()} · Enabled: {String(v.enabled)}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
