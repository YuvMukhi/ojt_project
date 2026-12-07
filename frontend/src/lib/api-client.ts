"use client";

import { authClient } from "@/lib/auth-client";
import type {
  AccessProfile,
  ChatQueryRequest,
  ChatQueryResponse,
  ConversationDetailOut,
  ConversationOut,
  MeResponse,
  MetricOut,
  PolicyOut,
  QueryAuditOut,
  ReportJobOut,
  TemplateOut,
  UploadedFileOut,
} from "@/lib/api-types";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

// In-memory short-lived token cache ONLY (never persisted to localStorage)
let cachedJwt: { token: string; expiresAt: number } | null = null;

async function getBearerToken(): Promise<string> {
  const now = Date.now();
  if (cachedJwt && cachedJwt.expiresAt > now + 15_000) {
    return cachedJwt.token;
  }
  const { data, error } = await authClient.token();
  if (error || !data?.token) {
    cachedJwt = null;
    throw new Error(error?.message || "Authentication session expired. Please sign in again.");
  }
  // Cache in memory for up to 5 minutes
  cachedJwt = { token: data.token, expiresAt: now + 5 * 60 * 1000 };
  return data.token;
}

export function clearInMemoryToken() {
  cachedJwt = null;
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = await getBearerToken();
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });

  if (res.status === 204) {
    return undefined as T;
  }

  const text = await res.text();
  const payload = text ? JSON.parse(text) : null;

  if (!res.ok) {
    const detail = payload?.detail || res.statusText || "API request failed";
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return payload as T;
}

export const api = {
  // Auth / Me
  getMe: () => apiFetch<MeResponse>("/api/me"),

  // Chat
  queryChat: (body: ChatQueryRequest) =>
    apiFetch<ChatQueryResponse>("/api/chat/query", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  listConversations: () => apiFetch<ConversationOut[]>("/api/chat/conversations"),
  getConversation: (id: string) => apiFetch<ConversationDetailOut>(`/api/chat/conversations/${id}`),

  // Files
  listFiles: () => apiFetch<UploadedFileOut[]>("/api/files"),
  uploadFile: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiFetch<UploadedFileOut>("/api/files", { method: "POST", body: form });
  },
  deleteFile: (id: string) => apiFetch<void>(`/api/files/${id}`, { method: "DELETE" }),

  // Templates
  listTemplates: () => apiFetch<TemplateOut[]>("/api/templates"),
  uploadTemplate: (file: File, name?: string) => {
    const form = new FormData();
    form.append("file", file);
    if (name) form.append("name", name);
    return apiFetch<TemplateOut>("/api/templates", { method: "POST", body: form });
  },

  // Reports
  listReports: () => apiFetch<ReportJobOut[]>("/api/reports"),
  createReport: (body: { template_id: string; request: string; file_ids?: string[] }) =>
    apiFetch<ReportJobOut>("/api/reports", { method: "POST", body: JSON.stringify(body) }),
  getReport: (id: string) => apiFetch<ReportJobOut>(`/api/reports/${id}`),
  downloadReportBlob: async (id: string): Promise<Blob> => {
    const token = await getBearerToken();
    const res = await fetch(`${API_BASE}/api/reports/${id}/download`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) throw new Error("Failed to download report");
    return res.blob();
  },

  // Admin
  listUsers: () => apiFetch<AccessProfile[]>("/api/admin/users"),
  updateUser: (
    userId: string,
    body: Partial<Pick<AccessProfile, "role" | "level" | "department" | "region">>
  ) =>
    apiFetch<AccessProfile>(`/api/admin/users/${userId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  listPolicies: () => apiFetch<PolicyOut[]>("/api/admin/policies"),
  upsertPolicy: (body: Omit<PolicyOut, "id"> & { id?: string }) =>
    apiFetch<PolicyOut>("/api/admin/policies", { method: "PUT", body: JSON.stringify(body) }),
  listMetrics: () => apiFetch<MetricOut[]>("/api/admin/metrics"),
  upsertMetric: (body: Omit<MetricOut, "id"> & { id?: string }) =>
    apiFetch<MetricOut>("/api/admin/metrics", { method: "PUT", body: JSON.stringify(body) }),
  listAudit: (params?: { status?: string; user_id?: string }) => {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.user_id) qs.set("user_id", params.user_id);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<QueryAuditOut[]>(`/api/admin/audit${suffix}`);
  },
};
