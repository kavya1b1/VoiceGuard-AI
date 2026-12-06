import React, { useEffect, useState } from "react";
import { FileAudio, FileText, X } from "lucide-react";
import { apiClient } from "../services/apiClient";

interface IngestModalProps {
  open: boolean;
  onClose: () => void;
  onSuccess: (conversationId: string) => void;
}

export function IngestModal({ open, onClose, onSuccess }: IngestModalProps) {
  const [mode, setMode] = useState<"transcript" | "audio">("transcript");
  const [externalCallId, setExternalCallId] = useState("");
  const [agentId, setAgentId] = useState("agent-loan-origination-01");
  const [idempotencyKey, setIdempotencyKey] = useState("");
  const [transcript, setTranscript] = useState(
    "Agent: Hello, this call is being recorded for compliance.\nCustomer: What return do I get on this bond?\nAgent: I assure you it has a guaranteed return of 18% with zero risk."
  );
  const [audioFile, setAudioFile] = useState<File | null>(null);
  const [fallbackTranscript, setFallbackTranscript] = useState("");
  const [sttSimulated, setSttSimulated] = useState(true);

  useEffect(() => {
    apiClient
      .getPublicConfig()
      .then((cfg) => setSttSimulated(cfg.stt_simulated))
      .catch(() => setSttSimulated(true));
  }, []);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      if (mode === "transcript") {
        const res = await apiClient.ingestTranscript({
          external_call_id: externalCallId.trim() || undefined,
          agent_id: agentId.trim() || "voice-agent-default",
          idempotency_key: idempotencyKey.trim() || undefined,
          transcript,
          process_sync: true,
        });
        onSuccess(res.conversation.id);
      } else {
        if (!audioFile) {
          setError("Please select an audio recording (.wav, .mp3, .m4a, .ogg, .flac, .webm).");
          setSubmitting(false);
          return;
        }
        if (sttSimulated && !fallbackTranscript.trim()) {
          setError("No speech-to-text provider is configured: paste the transcript below (it will be labelled simulated).");
          setSubmitting(false);
          return;
        }
        const fd = new FormData();
        fd.append("file", audioFile);
        fd.append("agent_id", agentId.trim() || "voice-agent-default");
        if (externalCallId.trim()) fd.append("external_call_id", externalCallId.trim());
        if (idempotencyKey.trim()) fd.append("idempotency_key", idempotencyKey.trim());
        if (fallbackTranscript.trim()) fd.append("fallback_transcript", fallbackTranscript.trim());
        fd.append("process_sync", "true");
        const res = await apiClient.ingestAudio(fd);
        onSuccess(res.conversation.id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit conversation.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm">
      <div className="w-full max-w-2xl rounded-2xl border border-slate-200 bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div>
            <h2 className="text-lg font-semibold text-slate-900">Ingest & Audit Conversation</h2>
            <p className="text-xs text-slate-500">
              Submit a transcript or audio recording for immediate policy, AI, and verification auditing.
            </p>
          </div>
          <button onClick={onClose} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600">
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-6">
          <div className="flex gap-2 rounded-lg bg-slate-100 p-1">
            <button
              type="button"
              onClick={() => setMode("transcript")}
              className={`flex flex-1 items-center justify-center gap-2 rounded-md py-2 text-sm font-medium transition ${
                mode === "transcript" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <FileText className="h-4 w-4" />
              Text Transcript
            </button>
            <button
              type="button"
              onClick={() => setMode("audio")}
              className={`flex flex-1 items-center justify-center gap-2 rounded-md py-2 text-sm font-medium transition ${
                mode === "audio" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <FileAudio className="h-4 w-4" />
              Audio Recording
            </button>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label className="block text-xs font-medium text-slate-700">External Call ID</label>
              <input
                type="text"
                value={externalCallId}
                onChange={(e) => setExternalCallId(e.target.value)}
                placeholder="CALL-2026-001"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Voice Agent ID</label>
              <input
                type="text"
                required
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Idempotency Key</label>
              <input
                type="text"
                value={idempotencyKey}
                onChange={(e) => setIdempotencyKey(e.target.value)}
                placeholder="Optional unique key"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          {mode === "transcript" ? (
            <div>
              <label className="block text-xs font-medium text-slate-700">
                Conversation Transcript (prefix lines with Agent: or Customer:)
              </label>
              <textarea
                rows={7}
                required
                value={transcript}
                onChange={(e) => setTranscript(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 p-3 font-mono text-xs leading-relaxed focus:border-indigo-500 focus:outline-none"
              />
            </div>
          ) : (
            <div className="space-y-3">
              <div>
                <label className="block text-xs font-medium text-slate-700">Audio File (.wav, .mp3, .m4a, .ogg, .flac, .webm)</label>
                <input
                  type="file"
                  accept=".wav,.mp3,.m4a,.ogg,.flac,.webm"
                  onChange={(e) => setAudioFile(e.target.files?.[0] || null)}
                  className="mt-1 block w-full rounded-lg border border-slate-300 p-2 text-sm file:mr-4 file:rounded-md file:border-0 file:bg-indigo-50 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-indigo-700"
                />
              </div>
              <div>
                {sttSimulated && (
                  <div className="mb-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-[11px] text-amber-900" data-testid="stt-simulated-notice">
                    Demo mode: no speech recognition is performed. The transcript you provide is used as-is and the
                    result is labelled <strong>simulated</strong> (it is not derived from the audio).
                  </div>
                )}
                <label className="block text-xs font-medium text-slate-700">
                  {sttSimulated ? "Transcript (required in demo mode)" : "Optional Transcript Fallback"}
                </label>
                <textarea
                  rows={3}
                  value={fallbackTranscript}
                  onChange={(e) => setFallbackTranscript(e.target.value)}
                  placeholder={sttSimulated ? "Agent: ...\nCustomer: ..." : "Optional transcript if testing fallback..."}
                  className="mt-1 w-full rounded-lg border border-slate-300 p-2.5 text-xs focus:border-indigo-500 focus:outline-none"
                />
              </div>
            </div>
          )}

          {error && <div className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</div>}

          <div className="flex justify-end gap-3 border-t border-slate-200 pt-4">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
            >
              {submitting ? "Auditing..." : "Run Compliance Audit"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
