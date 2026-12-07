"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import {
  ChevronDown,
  ChevronRight,
  Code2,
  Database,
  Download,
  FileSpreadsheet,
  Loader2,
  MessageSquarePlus,
  Plus,
  Send,
  ShieldAlert,
  Sparkles,
  X,
} from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { ChartRenderer } from "@/components/chat/chart-renderer";
import { Badge, Button, Card, Input, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api-client";
import type { ChartSpec, MessageOut } from "@/lib/api-types";
import { cn } from "@/lib/utils";

const SUGGESTED_PROMPTS = [
  "What is our overall attrition rate by department?",
  "Show 2026 budget utilization by department",
  "Top 5 vendors by approved expense spend",
  "Compare average tenure and job satisfaction by region",
];

function SqlCollapsible({ sql }: { sql: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface-muted)]/60">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between px-3.5 py-2 text-xs font-medium text-[var(--text-muted)] hover:text-[var(--text)] cursor-pointer"
      >
        <span className="flex items-center gap-1.5">
          <Code2 className="h-3.5 w-3.5" />
          View governed SQL
        </span>
        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
      </button>
      {open && (
        <pre className="overflow-x-auto border-t border-[var(--border)] p-3.5 text-xs font-mono text-[var(--text)]">
          {sql}
        </pre>
      )}
    </div>
  );
}

function downloadCsv(columns: string[], rows: Record<string, unknown>[]) {
  const esc = (v: unknown) => {
    const s = v === null || v === undefined ? "" : String(v);
    return /[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
  };
  const lines = [
    columns.map(esc).join(","),
    ...rows.map((r) => columns.map((c) => esc(r[c])).join(",")),
  ];
  const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `insightforge-result-${Date.now()}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

function ResultTable({
  columns,
  rows,
}: {
  columns: string[];
  rows: Record<string, unknown>[];
}) {
  if (!columns.length || !rows.length) return null;
  return (
    <div className="space-y-2">
      <div className="flex justify-end">
        <Button variant="outline" size="sm" onClick={() => downloadCsv(columns, rows)}>
          <Download className="h-3.5 w-3.5" />
          Export CSV
        </Button>
      </div>
      <div className="overflow-x-auto rounded-xl border border-[var(--border)]">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-[var(--border)] bg-[var(--surface-muted)]/80 text-[var(--text-muted)]">
            <tr>
              {columns.map((c) => (
                <th key={c} className="whitespace-nowrap px-3 py-2 font-semibold">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border)]">
            {rows.slice(0, 50).map((row, idx) => (
              <tr key={idx} className="hover:bg-[var(--surface-muted)]/40">
                {columns.map((c) => (
                  <td key={c} className="whitespace-nowrap px-3 py-2">
                    {row[c] === null || row[c] === undefined ? "—" : String(row[c])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length > 50 && (
          <div className="border-t border-[var(--border)] px-3 py-1.5 text-[11px] text-[var(--text-muted)]">
            Showing first 50 of {rows.length} rows (use Export CSV for full result)
          </div>
        )}
      </div>
    </div>
  );
}

export default function ChatPage() {
  const qc = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null);
  const [selectedFileIds, setSelectedFileIds] = useState<string[]>([]);

  const { data: conversations, isLoading: loadingConvs } = useQuery({
    queryKey: ["conversations"],
    queryFn: api.listConversations,
  });

  const { data: activeConv, isLoading: loadingThread } = useQuery({
    queryKey: ["conversation", activeConvId],
    queryFn: () => api.getConversation(activeConvId!),
    enabled: Boolean(activeConvId),
  });

  const { data: uploadedFiles } = useQuery({
    queryKey: ["files"],
    queryFn: api.listFiles,
  });

  const uploadMut = useMutation({
    mutationFn: api.uploadFile,
    onSuccess: (res) => {
      toast.success(`Uploaded & attached ${res.original_name} (${res.profile_json.row_count} rows)`);
      setSelectedFileIds((prev) => (prev.includes(res.id) ? prev : [...prev, res.id]));
      qc.invalidateQueries({ queryKey: ["files"] });
    },
    onError: (err: Error) => toast.error(err.message || "File upload failed"),
  });

  const askMutation = useMutation({
    mutationFn: api.queryChat,
    onSuccess: (res) => {
      setPendingQuestion(null);
      setActiveConvId(res.conversation_id);
      qc.invalidateQueries({ queryKey: ["conversations"] });
      qc.invalidateQueries({ queryKey: ["conversation", res.conversation_id] });
      if (res.status === "blocked") {
        toast.warning("Query blocked by governance policy");
      }
    },
    onError: (err: Error) => {
      setPendingQuestion(null);
      toast.error(err.message || "Failed to reach API. Make sure backend is running on port 8000.");
    },
  });

  function handleSend(q?: string) {
    const prompt = (q ?? question).trim();
    if (!prompt || askMutation.isPending) return;
    setQuestion("");
    setPendingQuestion(prompt);
    askMutation.mutate({
      question: prompt,
      conversation_id: activeConvId,
      file_ids: selectedFileIds.length ? selectedFileIds : undefined,
    });
  }

  function handleQuickUpload(fileList: FileList | null) {
    if (!fileList) return;
    Array.from(fileList).forEach((f) => uploadMut.mutate(f));
    if (fileInputRef.current) fileInputRef.current.value = "";
  }

  function toggleFile(id: string) {
    setSelectedFileIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  }

  const messages: MessageOut[] = activeConv?.messages ?? [];

  return (
    <div className="flex h-[calc(100vh-3.5rem)] lg:h-screen">
      {/* Conversation History Sidebar */}
      <aside className="hidden w-64 shrink-0 flex-col border-r border-[var(--border)] bg-[var(--surface)]/60 p-3 md:flex">
        <Button
          variant="outline"
          size="sm"
          className="mb-3 w-full justify-start"
          onClick={() => {
            setActiveConvId(null);
            setPendingQuestion(null);
          }}
        >
          <MessageSquarePlus className="h-4 w-4" />
          New analysis
        </Button>

        <div className="flex-1 space-y-1 overflow-y-auto">
          {loadingConvs ? (
            <div className="space-y-2 p-1">
              <Skeleton className="h-9 w-full" />
              <Skeleton className="h-9 w-full" />
              <Skeleton className="h-9 w-full" />
            </div>
          ) : conversations && conversations.length > 0 ? (
            conversations.map((c) => (
              <button
                key={c.id}
                onClick={() => setActiveConvId(c.id)}
                className={cn(
                  "w-full truncate rounded-lg px-3 py-2 text-left text-xs font-medium transition-colors cursor-pointer",
                  activeConvId === c.id
                    ? "bg-[var(--accent-soft)] text-[var(--accent)]"
                    : "text-[var(--text-muted)] hover:bg-[var(--surface-muted)] hover:text-[var(--text)]"
                )}
              >
                {c.title}
              </button>
            ))
          ) : (
            <p className="px-2 py-6 text-center text-xs text-[var(--text-muted)]">
              No conversations yet. Ask a question to begin.
            </p>
          )}
        </div>
      </aside>

      {/* Main Chat Workspace */}
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex-1 overflow-y-auto p-4 sm:p-6">
          <div className="mx-auto max-w-4xl space-y-5">
            {loadingThread ? (
              <div className="space-y-4">
                <Skeleton className="h-20 w-3/4" />
                <Skeleton className="h-44 w-full" />
              </div>
            ) : messages.length === 0 && !pendingQuestion ? (
              <div className="py-12 text-center">
                <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-[var(--accent-soft)] text-[var(--accent)]">
                  <Sparkles className="h-6 w-6" />
                </div>
                <h1 className="text-xl font-semibold">Ask InsightForge anything</h1>
                <p className="mx-auto mt-1 max-w-md text-sm text-[var(--text-muted)]">
                  Query company HR & Finance data or click the <strong>+</strong> button below to
                  upload CSV/Excel files and chat with them directly.
                </p>
                <div className="mx-auto mt-6 grid max-w-2xl grid-cols-1 gap-2.5 sm:grid-cols-2">
                  {(selectedFileIds.length > 0
                    ? [
                        "Summarize my uploaded files",
                        "What are the columns in my uploaded files?",
                        "Show top 10 rows from the dataset",
                        "Find key totals and averages in my uploaded data",
                      ]
                    : SUGGESTED_PROMPTS
                  ).map((prompt) => (
                    <button
                      key={prompt}
                      onClick={() => handleSend(prompt)}
                      className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3.5 text-left text-xs font-medium text-[var(--text)] shadow-sm transition-all hover:border-[var(--accent)] hover:shadow cursor-pointer"
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <>
                {messages.map((msg) => (
                  <motion.div
                    key={msg.id}
                    initial={{ opacity: 0, y: 6 }}
                    animate={{ opacity: 1, y: 0 }}
                    className={cn("flex", msg.role === "user" ? "justify-end" : "justify-start")}
                  >
                    {msg.role === "user" ? (
                      <div className="max-w-xl rounded-2xl bg-[var(--accent)] px-4 py-3 text-sm text-white shadow-sm">
                        {msg.content}
                      </div>
                    ) : msg.status === "blocked" ? (
                      <Card className="w-full border-amber-500/40 bg-amber-500/5 p-5">
                        <div className="flex items-start gap-3">
                          <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-600 dark:text-amber-400" />
                          <div className="space-y-2">
                            <div className="flex items-center gap-2">
                              <span className="text-sm font-semibold">Blocked by Policy</span>
                              <Badge variant="warning">Governance Guard</Badge>
                            </div>
                            <p className="text-sm text-[var(--text-muted)]">
                              {msg.block_reason || msg.content}
                            </p>
                            {msg.sql_text && <SqlCollapsible sql={msg.sql_text} />}
                          </div>
                        </div>
                      </Card>
                    ) : (
                      <Card className="w-full space-y-4 p-5">
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-2 text-xs font-semibold text-[var(--accent)]">
                            <Database className="h-3.5 w-3.5" />
                            InsightForge Analyst
                          </div>
                          {msg.result_json && (
                            <Badge>{msg.result_json.row_count} row(s)</Badge>
                          )}
                        </div>

                        <p className="text-sm leading-relaxed whitespace-pre-wrap">{msg.content}</p>

                        {msg.chart_spec && <ChartRenderer spec={msg.chart_spec as ChartSpec} />}

                        {msg.result_json && (
                          <ResultTable
                            columns={msg.result_json.columns}
                            rows={msg.result_json.rows}
                          />
                        )}

                        {msg.sql_text && <SqlCollapsible sql={msg.sql_text} />}
                      </Card>
                    )}
                  </motion.div>
                ))}

                {pendingQuestion && (
                  <>
                    <div className="flex justify-end">
                      <div className="max-w-xl rounded-2xl bg-[var(--accent)] px-4 py-3 text-sm text-white shadow-sm">
                        {pendingQuestion}
                      </div>
                    </div>
                    <Card className="space-y-3 p-5">
                      <div className="flex items-center gap-2 text-xs font-medium text-[var(--accent)]">
                        <Loader2 className="h-4 w-4 animate-spin" />
                        Generating governed SQL & analyzing results...
                      </div>
                      <Skeleton className="h-12 w-full" />
                    </Card>
                  </>
                )}
              </>
            )}
          </div>
        </div>

        {/* Composer with + Upload button on the left */}
        <div className="border-t border-[var(--border)] bg-[var(--surface)] p-4">
          <div className="mx-auto max-w-4xl space-y-2.5">
            {uploadedFiles && uploadedFiles.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[11px] font-medium text-[var(--text-muted)]">
                  Attached files:
                </span>
                {uploadedFiles.map((f) => {
                  const selected = selectedFileIds.includes(f.id);
                  return (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() => toggleFile(f.id)}
                      className={cn(
                        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer",
                        selected
                          ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]"
                          : "border-[var(--border)] bg-[var(--surface-muted)]/50 text-[var(--text-muted)] hover:text-[var(--text)]"
                      )}
                    >
                      <FileSpreadsheet className="h-3 w-3" />
                      {f.original_name}
                      {selected && <X className="h-3 w-3" />}
                    </button>
                  );
                })}
              </div>
            )}

            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleSend();
              }}
              className="flex items-center gap-2"
            >
              <input
                ref={fileInputRef}
                type="file"
                accept=".csv,.xlsx"
                multiple
                className="hidden"
                onChange={(e) => handleQuickUpload(e.target.files)}
              />
              <Button
                type="button"
                variant="outline"
                size="md"
                className="h-10 w-10 shrink-0 rounded-xl p-0"
                title="Upload CSV or Excel file to chat with"
                disabled={uploadMut.isPending}
                onClick={() => fileInputRef.current?.click()}
              >
                {uploadMut.isPending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Plus className="h-5 w-5" />
                )}
              </Button>

              <Input
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder={
                  selectedFileIds.length > 0
                    ? "Ask a question about your attached CSV/Excel files..."
                    : "Ask a question about HR, finance, or click + to upload CSV/Excel files..."
                }
                disabled={askMutation.isPending}
              />
              <Button type="submit" disabled={askMutation.isPending || !question.trim()}>
                <Send className="h-4 w-4" />
                Ask
              </Button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
}
