"use client";

import {
  ChevronDown,
  ChevronRight,
  Code2,
  Download,
  FileSpreadsheet,
  Loader2,
  Plus,
  Presentation,
  RotateCcw,
  Send,
  Trash2,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { DataChart } from "@/components/data-chart";
import { type DataQueryResult, type DatasetFile, workspaceApi } from "@/lib/api";

interface ThreadItem {
  id: string;
  question: string;
  result?: DataQueryResult;
  loading?: boolean;
}

function exportCsv(columns: string[], rows: Record<string, unknown>[]) {
  const esc = (v: unknown) => {
    const s = v === null || v === undefined ? "" : String(v);
    return /[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
  };
  const csv = [
    columns.map(esc).join(","),
    ...rows.map((r) => columns.map((c) => esc(r[c])).join(",")),
  ].join("\n");
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `analysis-result-${Date.now()}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

function SqlDrawer({ sql }: { sql: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-md border border-[var(--border)] bg-[var(--surface-subtle)]">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between px-3 py-2 text-xs font-medium text-[var(--text-muted)] hover:text-[var(--text)] cursor-pointer"
      >
        <span className="flex items-center gap-1.5">
          <Code2 className="h-3.5 w-3.5" />
          SQL Query
        </span>
        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
      </button>
      {open && (
        <pre className="overflow-x-auto border-t border-[var(--border)] p-3 text-xs font-mono text-[var(--text)]">
          {sql}
        </pre>
      )}
    </div>
  );
}

export function DataWorkspace({
  onSendToStudio,
}: {
  onSendToStudio: (briefText: string) => void;
}) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [sessionId] = useState(() => `sess-${Date.now()}`);
  const [files, setFiles] = useState<DatasetFile[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [uploading, setUploading] = useState(false);
  const [question, setQuestion] = useState("");
  const [thread, setThread] = useState<ThreadItem[]>([]);

  async function refreshFiles() {
    try {
      const list = await workspaceApi.listFiles();
      setFiles(list);
      setSelectedIds((prev) =>
        prev.length > 0 ? prev.filter((id) => list.some((f) => f.id === id)) : list.map((f) => f.id)
      );
    } catch {
      // Backend might still be starting
    }
  }

  useEffect(() => {
    refreshFiles();
  }, []);

  async function handleUpload(fileList: FileList | null) {
    if (!fileList || fileList.length === 0) return;
    setUploading(true);
    try {
      for (const f of Array.from(fileList)) {
        const uploaded = await workspaceApi.uploadFile(f);
        setFiles((prev) => [uploaded, ...prev]);
        setSelectedIds((prev) => (prev.includes(uploaded.id) ? prev : [...prev, uploaded.id]));
        toast.success(`Loaded ${uploaded.filename} (${uploaded.row_count} rows)`);
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function handleDelete(id: string) {
    try {
      await workspaceApi.deleteFile(id);
      setFiles((prev) => prev.filter((f) => f.id !== id));
      setSelectedIds((prev) => prev.filter((x) => x !== id));
      toast.success("Dataset removed");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not delete file");
    }
  }

  async function handleAsk(promptOverride?: string) {
    const q = (promptOverride ?? question).trim();
    if (!q) return;
    setQuestion("");

    const itemId = `turn-${Date.now()}`;
    setThread((prev) => [...prev, { id: itemId, question: q, loading: true }]);

    try {
      const res = await workspaceApi.queryData({
        question: q,
        session_id: sessionId,
        file_ids: selectedIds.length > 0 ? selectedIds : undefined,
      });
      setThread((prev) =>
        prev.map((t) => (t.id === itemId ? { ...t, loading: false, result: res } : t))
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not reach backend API";
      setThread((prev) =>
        prev.map((t) =>
          t.id === itemId
            ? {
                ...t,
                loading: false,
                result: {
                  status: "error",
                  answer: msg,
                  columns: [],
                  rows: [],
                  row_count: 0,
                  context_mode: "INDEPENDENT",
                  join_paths: [],
                  latency_ms: 0,
                },
              }
            : t
        )
      );
      toast.error(msg);
    }
  }

  async function handleReset() {
    setThread([]);
    try {
      await workspaceApi.resetSession(sessionId);
    } catch {
      // ignore
    }
    toast.success("Analysis session cleared");
  }

  function buildStudioBrief(item: ThreadItem): string {
    const res = item.result;
    if (!res) return item.question;
    const previewRows = res.rows
      .slice(0, 8)
      .map((r) => res.columns.map((c) => `${c}: ${r[c]}`).join(" | "))
      .join("\n");
    return `## ${item.question}\n${res.answer}\n\n## Supporting Data\n${previewRows}`;
  }

  return (
    <div className="flex h-[calc(100vh-3.5rem)]">
      {/* Left Dataset Panel */}
      <aside className="hidden w-72 shrink-0 flex-col border-r border-[var(--border)] bg-white md:flex">
        <div className="flex items-center justify-between border-b border-[var(--border)] px-4 py-3">
          <span className="text-xs font-semibold uppercase tracking-wide text-[var(--text-muted)]">
            Loaded Datasets ({files.length})
          </span>
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading}
            className="inline-flex items-center gap-1 rounded border border-[var(--border)] bg-[var(--surface-subtle)] px-2 py-1 text-xs font-medium text-[var(--text)] hover:bg-gray-100 cursor-pointer"
          >
            <Plus className="h-3.5 w-3.5" />
            Add
          </button>
        </div>

        <div className="flex-1 space-y-2 overflow-y-auto p-3">
          {files.length === 0 ? (
            <div className="rounded-md border border-dashed border-[var(--border)] p-4 text-center text-xs text-[var(--text-muted)]">
              No CSV or Excel files loaded. Click <strong>+</strong> below or <strong>Add</strong> above to upload.
            </div>
          ) : (
            files.map((f) => {
              const checked = selectedIds.includes(f.id);
              return (
                <div
                  key={f.id}
                  className={`rounded-md border p-2.5 text-xs transition-colors ${
                    checked
                      ? "border-[var(--accent)] bg-[var(--accent-soft)]/50"
                      : "border-[var(--border)] bg-white"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <label className="flex min-w-0 flex-1 items-start gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setSelectedIds((prev) =>
                            prev.includes(f.id) ? prev.filter((x) => x !== f.id) : [...prev, f.id]
                          )
                        }
                        className="mt-0.5 accent-[var(--accent)]"
                      />
                      <div className="min-w-0">
                        <div className="truncate font-medium text-[var(--text)]">{f.filename}</div>
                        <div className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                          {f.row_count.toLocaleString()} rows • {f.sheet_count}{" "}
                          {f.sheet_count === 1 ? "sheet" : "sheets"}
                        </div>
                      </div>
                    </label>
                    <button
                      type="button"
                      onClick={() => handleDelete(f.id)}
                      className="rounded p-1 text-[var(--text-muted)] hover:bg-red-50 hover:text-red-600 cursor-pointer"
                      title="Remove dataset"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>

        <div className="border-t border-[var(--border)] p-3">
          <button
            type="button"
            onClick={handleReset}
            className="flex w-full items-center justify-center gap-1.5 rounded-md border border-[var(--border)] px-3 py-1.5 text-xs font-medium text-[var(--text-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--text)] cursor-pointer"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Clear Session
          </button>
        </div>
      </aside>

      {/* Main Query & Results Column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex-1 overflow-y-auto p-5">
          <div className="mx-auto max-w-4xl space-y-5">
            {thread.length === 0 ? (
              <div className="rounded-lg border border-[var(--border)] bg-white p-8">
                <h2 className="text-base font-semibold text-[var(--text)]">Data Analysis Workspace</h2>
                <p className="mt-1 text-sm text-[var(--text-muted)]">
                  Upload CSV or multi-sheet Excel workbooks using the <strong>+</strong> button
                  below, then query, join, summarize, chart, or export results. Supports multi-turn
                  follow-ups and automatic cross-file join detection.
                </p>
                <div className="mt-5 grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {[
                    "Summarize my uploaded datasets",
                    "What are the column names?",
                    "Show top 10 records sorted by highest value",
                    "Calculate totals and averages grouped by category",
                  ].map((sample) => (
                    <button
                      key={sample}
                      type="button"
                      onClick={() => handleAsk(sample)}
                      className="rounded-md border border-[var(--border)] bg-[var(--surface-subtle)] px-3.5 py-2.5 text-left text-xs font-medium text-[var(--text)] hover:border-[var(--accent)] hover:bg-[var(--accent-soft)]/40 cursor-pointer"
                    >
                      {sample}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              thread.map((item) => (
                <div key={item.id} className="space-y-3">
                  {/* User Query Header */}
                  <div className="flex items-center justify-between rounded-md border border-[var(--border)] bg-[var(--surface-subtle)] px-4 py-2.5">
                    <span className="text-sm font-medium text-[var(--text)]">{item.question}</span>
                    {item.result && (
                      <div className="flex items-center gap-2 text-[11px] text-[var(--text-muted)]">
                        <span className="rounded border border-[var(--border)] bg-white px-2 py-0.5 font-medium">
                          {item.result.context_mode === "RELATED" ? "Follow-up" : "Standalone"}
                        </span>
                        <span>{item.result.latency_ms} ms</span>
                      </div>
                    )}
                  </div>

                  {/* Result Card */}
                  {item.loading ? (
                    <div className="flex items-center gap-2 rounded-md border border-[var(--border)] bg-white p-4 text-xs text-[var(--text-muted)]">
                      <Loader2 className="h-4 w-4 animate-spin text-[var(--accent)]" />
                      Executing query...
                    </div>
                  ) : item.result ? (
                    <div className="space-y-4 rounded-md border border-[var(--border)] bg-white p-5">
                      <p className="text-sm leading-relaxed text-[var(--text)]">
                        {item.result.answer}
                      </p>

                      {item.result.join_paths.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                          <span className="font-medium text-[var(--text-muted)]">Validated joins:</span>
                          {item.result.join_paths.map((jp, i) => (
                            <span
                              key={i}
                              className="rounded bg-[var(--success-soft)] px-2 py-0.5 font-mono text-[var(--success)]"
                            >
                              {jp}
                            </span>
                          ))}
                        </div>
                      )}

                      {item.result.chart_spec && <DataChart spec={item.result.chart_spec} />}

                      {item.result.columns.length > 0 && item.result.rows.length > 0 && (
                        <div className="space-y-2">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="text-xs text-[var(--text-muted)]">
                              {item.result.row_count} row(s)
                            </span>
                            <div className="flex items-center gap-2">
                              <button
                                type="button"
                                onClick={() => exportCsv(item.result!.columns, item.result!.rows)}
                                className="inline-flex items-center gap-1.5 rounded border border-[var(--border)] bg-white px-2.5 py-1 text-xs font-medium text-[var(--text)] hover:bg-[var(--surface-subtle)] cursor-pointer"
                              >
                                <Download className="h-3.5 w-3.5" />
                                Export CSV
                              </button>
                              <button
                                type="button"
                                onClick={() => onSendToStudio(buildStudioBrief(item))}
                                className="inline-flex items-center gap-1.5 rounded bg-[var(--accent)] px-2.5 py-1 text-xs font-medium text-white hover:bg-[var(--accent-hover)] cursor-pointer"
                              >
                                <Presentation className="h-3.5 w-3.5" />
                                Send to Document Studio
                              </button>
                            </div>
                          </div>

                          <div className="overflow-x-auto rounded-md border border-[var(--border)]">
                            <table className="w-full text-left text-xs">
                              <thead className="border-b border-[var(--border)] bg-[var(--surface-subtle)] text-[var(--text-muted)]">
                                <tr>
                                  {item.result.columns.map((c) => (
                                    <th key={c} className="whitespace-nowrap px-3 py-2 font-semibold">
                                      {c}
                                    </th>
                                  ))}
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-[var(--border)]">
                                {item.result.rows.slice(0, 50).map((row, idx) => (
                                  <tr key={idx} className="hover:bg-[var(--surface-subtle)]">
                                    {item.result!.columns.map((c) => (
                                      <td key={c} className="whitespace-nowrap px-3 py-2">
                                        {row[c] === null || row[c] === undefined ? "—" : String(row[c])}
                                      </td>
                                    ))}
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        </div>
                      )}

                      {item.result.sql && <SqlDrawer sql={item.result.sql} />}
                    </div>
                  ) : null}
                </div>
              ))
            )}
          </div>
        </div>

        {/* Bottom Query Bar with + Upload Button on Left */}
        <div className="border-t border-[var(--border)] bg-white px-4 py-3">
          <div className="mx-auto max-w-4xl">
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv,.xlsx,.xls"
              multiple
              className="hidden"
              onChange={(e) => handleUpload(e.target.files)}
            />
            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleAsk();
              }}
              className="flex items-center gap-2"
            >
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={uploading}
                title="Upload CSV or Excel file"
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md border border-[var(--border)] bg-[var(--surface-subtle)] text-[var(--text)] hover:border-[var(--accent)] hover:text-[var(--accent)] cursor-pointer disabled:opacity-50"
              >
                {uploading ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Plus className="h-4 w-4" />
                )}
              </button>

              <input
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder={
                  files.length > 0
                    ? `Query ${selectedIds.length || files.length} selected dataset(s)...`
                    : "Click + to upload a CSV or Excel file, then enter your question..."
                }
                className="h-10 flex-1 rounded-md border border-[var(--border)] bg-white px-3.5 text-sm text-[var(--text)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent)] focus:outline-none"
              />

              <button
                type="submit"
                disabled={!question.trim()}
                className="inline-flex h-10 items-center gap-1.5 rounded-md bg-[var(--accent)] px-4 text-sm font-medium text-white hover:bg-[var(--accent-hover)] disabled:opacity-50 cursor-pointer"
              >
                <Send className="h-3.5 w-3.5" />
                Run
              </button>
            </form>
            {files.length > 0 && (
              <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px] text-[var(--text-muted)]">
                <FileSpreadsheet className="h-3 w-3" />
                <span>
                  Active:{" "}
                  {files
                    .filter((f) => selectedIds.includes(f.id))
                    .map((f) => f.filename)
                    .join(", ") || "All uploaded files"}
                </span>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
