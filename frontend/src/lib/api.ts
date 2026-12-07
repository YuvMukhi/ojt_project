export interface DatasetUnit {
  file_id: string;
  filename: string;
  sheet_name?: string | null;
  table_name: string;
  profile: {
    row_count: number;
    column_count: number;
    columns: {
      name: string;
      dtype: string;
      null_count: number;
      distinct_count: number;
      min?: number;
      max?: number;
      sample_values?: unknown[];
    }[];
  };
}

export interface DatasetFile {
  id: string;
  filename: string;
  size_bytes: number;
  sheet_count: number;
  row_count: number;
  units: DatasetUnit[];
}

export interface ChartSpec {
  type: "bar" | "line" | "pie" | "kpi";
  title: string;
  x_key?: string | null;
  y_keys: string[];
  data: Record<string, unknown>[];
}

export interface DataQueryResult {
  status: "ok" | "error";
  answer: string;
  sql?: string | null;
  columns: string[];
  rows: Record<string, unknown>[];
  row_count: number;
  chart_spec?: ChartSpec | null;
  context_mode: "INDEPENDENT" | "RELATED";
  join_paths: string[];
  latency_ms: number;
}

export interface StudioJob {
  id: string;
  workflow: string;
  prompt: string;
  file_type: "pptx" | "docx";
  filename: string;
  status: string;
  checks: Record<string, unknown>;
  created_at: string;
}

const API = "/backend";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API}${path}`, init);
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    throw new Error(data?.detail || res.statusText || "Request failed");
  }
  return data as T;
}

export const workspaceApi = {
  health: () => req<{ status: string }>("/health"),

  // Chat with Data
  listFiles: () => req<DatasetFile[]>("/api/data/files"),
  uploadFile: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return req<DatasetFile>("/api/data/files", { method: "POST", body: form });
  },
  deleteFile: (id: string) => req<void>(`/api/data/files/${id}`, { method: "DELETE" }),
  queryData: (body: { question: string; session_id: string; file_ids?: string[] }) =>
    req<DataQueryResult>("/api/data/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  resetSession: (sessionId: string) =>
    req<void>(`/api/data/sessions/${sessionId}/reset`, { method: "POST" }),

  // Document Studio
  listStudioJobs: () => req<StudioJob[]>("/api/studio/jobs"),
  runStudioWorkflow: (params: {
    workflow: string;
    prompt: string;
    primaryFile?: File | null;
    extraFiles?: File[];
  }) => {
    const form = new FormData();
    form.append("workflow", params.workflow);
    form.append("prompt", params.prompt);
    if (params.primaryFile) form.append("primary_file", params.primaryFile);
    (params.extraFiles || []).forEach((f) => form.append("extra_files", f));
    return req<StudioJob>("/api/studio/run", { method: "POST", body: form });
  },
  downloadUrl: (jobId: string) => `${API}/api/studio/jobs/${jobId}/download`,
};
