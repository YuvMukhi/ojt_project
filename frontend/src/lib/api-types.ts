export type RoleType = "viewer" | "analyst" | "manager" | "admin";
export type DepartmentType = "none" | "talent" | "finance" | "all";

export interface AccessProfile {
  user_id: string;
  email: string;
  name: string;
  role: RoleType;
  level: number;
  department: DepartmentType;
  region?: string | null;
  updated_by?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface MeResponse {
  user_id: string;
  email: string;
  name: string;
  email_verified: boolean;
  access_profile: AccessProfile;
}

export interface ChartSpec {
  type: "bar" | "line" | "pie" | "area" | "kpi";
  title: string;
  x_key?: string | null;
  y_keys: string[];
  data: Record<string, unknown>[];
}

export interface ChatQueryRequest {
  question: string;
  conversation_id?: string | null;
  file_ids?: string[] | null;
}

export interface ChatQueryResponse {
  conversation_id: string;
  message_id: string;
  status: "ok" | "blocked" | "error";
  answer: string;
  sql?: string | null;
  columns: string[];
  rows: Record<string, unknown>[];
  row_count: number;
  chart_spec?: ChartSpec | null;
  block_reason?: string | null;
  source: "business" | "files";
  context_mode?: "INDEPENDENT" | "RELATED";
  join_summary?: string[];
  latency_ms: number;
}

export interface MessageOut {
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  sql_text?: string | null;
  result_json?: {
    columns: string[];
    rows: Record<string, unknown>[];
    row_count: number;
  } | null;
  chart_spec?: ChartSpec | null;
  status: "ok" | "blocked" | "error";
  block_reason?: string | null;
  file_ids?: string[] | null;
  created_at: string;
}

export interface ConversationOut {
  id: string;
  user_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetailOut extends ConversationOut {
  messages: MessageOut[];
}

export interface UploadedFileOut {
  id: string;
  user_id: string;
  original_name: string;
  table_name: string;
  size_bytes: number;
  profile_json: {
    row_count: number;
    column_count: number;
    columns: {
      name: string;
      dtype: string;
      null_count: number;
      distinct_count: number;
      min?: number;
      max?: number;
      mean?: number;
      sample_values?: unknown[];
    }[];
    sample_rows?: Record<string, unknown>[];
  };
  created_at: string;
  expires_at: string;
}

export interface TemplateOut {
  id: string;
  name: string;
  file_type: "pptx" | "docx";
  analysis_json: {
    file_type: string;
    slide_count?: number;
    section_count?: number;
    placeholders?: { name: string; kind: string; max_chars?: number }[];
  };
  uploaded_by: string;
  created_at: string;
}

export interface ReportJobOut {
  id: string;
  user_id: string;
  template_id: string;
  request_text: string;
  file_ids?: string[] | null;
  status: "queued" | "running" | "done" | "failed";
  progress: number;
  lineage_json?: {
    template_name?: string;
    qa_passed?: boolean;
    qa_auto_fixes?: string[];
    queries?: {
      query_id: string;
      question: string;
      sql?: string | null;
      status: string;
      row_count: number;
    }[];
  } | null;
  warnings_json?: string[] | null;
  error?: string | null;
  created_at: string;
  updated_at: string;
}

export interface PolicyOut {
  id: string;
  name: string;
  role: RoleType;
  level: number;
  department: DepartmentType;
  allowed_tables: string[];
  allowed_columns: Record<string, string[]>;
  masked_columns: Record<string, Record<string, string>>;
  row_filter_template: Record<string, string>;
  max_rows: number;
  is_active: boolean;
}

export interface MetricOut {
  id: string;
  name: string;
  synonyms: string[];
  sql_expression: string;
  description: string;
  table_hint?: string | null;
}

export interface QueryAuditOut {
  id: string;
  user_id: string;
  question: string;
  generated_sql?: string | null;
  validated_sql?: string | null;
  status: string;
  block_reason?: string | null;
  row_count: number;
  latency_ms: number;
  tokens_used: number;
  source: string;
  created_at: string;
}
