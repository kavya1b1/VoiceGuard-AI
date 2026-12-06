import type {
  AnalyticsOverview,
  AnalyticsViolations,
  AuditEvent,
  AuditFinding,
  ConversationDetail,
  PaginatedAuditEvents,
  PaginatedConversations,
  Policy,
  PublicConfig,
  SystemHealth,
  SystemMetrics,
  TokenResponse,
  User,
} from "../types/api";

const API_BASE = "/api/v1";
const TOKEN_KEY = "voiceguard_token";

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers || {});
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (res.status === 401) {
    setStoredToken(null);
  }

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) {
        detail = typeof errBody.detail === "string" ? errBody.detail : JSON.stringify(errBody.detail);
      }
    } catch {
      // keep default error
    }
    throw new Error(detail);
  }

  return (await res.json()) as T;
}

export const apiClient = {
  login(email: string, password: string, tenant_slug: string): Promise<TokenResponse> {
    return request<TokenResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password, tenant_slug }),
    });
  },

  getMe(): Promise<User> {
    return request<User>("/auth/me");
  },

  getAnalyticsOverview(): Promise<AnalyticsOverview> {
    return request<AnalyticsOverview>("/analytics/overview");
  },

  getAnalyticsViolations(): Promise<AnalyticsViolations> {
    return request<AnalyticsViolations>("/analytics/violations");
  },

  listConversations(params: Record<string, string | number | undefined>): Promise<PaginatedConversations> {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "") {
        qs.set(k, String(v));
      }
    });
    return request<PaginatedConversations>(`/conversations?${qs.toString()}`);
  },

  getConversationDetail(id: string): Promise<ConversationDetail> {
    return request<ConversationDetail>(`/conversations/${id}`);
  },

  getConversationFindings(id: string): Promise<AuditFinding[]> {
    return request<AuditFinding[]>(`/conversations/${id}/findings`);
  },

  getConversationAuditTrail(id: string): Promise<AuditEvent[]> {
    return request<AuditEvent[]>(`/conversations/${id}/audit-trail`);
  },

  ingestTranscript(payload: {
    external_call_id?: string;
    agent_id: string;
    idempotency_key?: string;
    transcript: string;
    process_sync?: boolean;
  }): Promise<{ conversation: ConversationDetail; idempotent_replay: boolean; message: string }> {
    return request("/conversations", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  ingestAudio(formData: FormData): Promise<{ conversation: ConversationDetail; message: string }> {
    return request("/conversations/audio", {
      method: "POST",
      body: formData,
    });
  },

  reprocessConversation(id: string, processSync = true): Promise<{ message: string }> {
    return request(`/conversations/${id}/reprocess?process_sync=${processSync}`, {
      method: "POST",
    });
  },

  listPolicies(): Promise<Policy[]> {
    return request<Policy[]>("/policies");
  },

  createPolicy(payload: {
    code: string;
    name: string;
    description: string;
    category: string;
    severity: string;
    detection_method: string;
    criticality_weight: number;
    enabled: boolean;
    rule_config: Record<string, unknown>;
  }): Promise<Policy> {
    return request<Policy>("/policies", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updatePolicy(
    id: string,
    payload: Partial<{
      name: string;
      description: string;
      category: string;
      severity: string;
      detection_method: string;
      criticality_weight: number;
      enabled: boolean;
      rule_config: Record<string, unknown>;
    }>
  ): Promise<Policy> {
    return request<Policy>(`/policies/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  listAuditLogs(params: Record<string, string | number | undefined>): Promise<PaginatedAuditEvents> {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "") {
        qs.set(k, String(v));
      }
    });
    return request<PaginatedAuditEvents>(`/audit-logs?${qs.toString()}`);
  },

  getPublicConfig(): Promise<PublicConfig> {
    return request<PublicConfig>("/system/public-config");
  },

  getSystemHealth(): Promise<SystemHealth> {
    return request<SystemHealth>("/system/health");
  },

  getSystemMetrics(): Promise<SystemMetrics> {
    return request<SystemMetrics>("/system/metrics");
  },
};
