"use client";

import {
  ChevronDown,
  ChevronRight,
  Code2,
  Database,
  Download,
  FileSpreadsheet,
  GitMerge,
  Layers,
  Loader2,
  Plus,
  Presentation,
  RotateCcw,
  Send,
  Table2,
  Trash2,
  UploadCloud,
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
    <div className="overflow-hidden rounded-lg border border-slate-200 bg-slate-50">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between px-3.5 py-2 text-xs font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-900 cursor-pointer"
      >
        <span className="flex items-center gap-1.5">
          <Code2 className="h-3.5 w-3.5 text-sky-600" />
          Inspect Generated SQL
        </span>
        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
      </button>
      {open && (
        <pre className="overflow-x-auto border-t border-slate-200 bg-slate-900 p-3.5 text-xs font-mono text-sky-100">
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
  const [expandedFileId, setExpandedFileId] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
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
        setExpandedFileId(uploaded.id);
        toast.success(`Loaded ${uploaded.filename} (${uploaded.row_count.toLocaleString()} rows)`);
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

  const totalRows = files.reduce((acc, f) => acc + f.row_count, 0);
  const totalSheets = files.reduce((acc, f) => acc + f.sheet_count, 0);

  return (
    <div
      className="flex h-[calc(100vh-4rem)]"
      onDragOver={(e) => {
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragging(false);
        handleUpload(e.dataTransfer.files);
      }}
    >
      {/* Left Dataset Explorer Sidebar */}
      <aside className="hidden w-80 shrink-0 flex-col border-r border-slate-200 bg-white md:flex">
        <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50/70 px-4 py-3.5">
          <div className="flex items-center gap-2">
            <Database className="h-4 w-4 text-sky-600" />
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-700">
              Datasets ({files.length})
            </span>
          </div>
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading}
            className="inline-flex items-center gap-1 rounded-md bg-sky-600 px-2.5 py-1 text-xs font-medium text-white shadow-xs hover:bg-sky-700 cursor-pointer"
          >
            <Plus className="h-3.5 w-3.5" />
            Upload
          </button>
        </div>

        <div className="flex-1 space-y-2.5 overflow-y-auto p-3.5">
          {files.length === 0 ? (
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              className="flex w-full flex-col items-center justify-center rounded-xl border-2 border-dashed border-sky-200 bg-sky-50/40 p-6 text-center transition-colors hover:border-sky-400 hover:bg-sky-50 cursor-pointer"
            >
              <UploadCloud className="mb-2 h-7 w-7 text-sky-600" />
              <span className="text-xs font-semibold text-slate-800">Drop CSV or Excel here</span>
              <span className="mt-1 text-[11px] text-slate-500">
                Supports multi-sheet .xlsx & cross-file joins
              </span>
            </button>
          ) : (
            files.map((f) => {
              const checked = selectedIds.includes(f.id);
              const expanded = expandedFileId === f.id;
              return (
                <div
                  key={f.id}
                  className={`rounded-lg border transition-all ${
                    checked
                      ? "border-sky-300 bg-sky-50/40 shadow-xs"
                      : "border-slate-200 bg-white hover:border-slate-300"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2 p-3">
                    <label className="flex min-w-0 flex-1 items-start gap-2.5 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setSelectedIds((prev) =>
                            prev.includes(f.id) ? prev.filter((x) => x !== f.id) : [...prev, f.id]
                          )
                        }
                        className="mt-0.5 h-3.5 w-3.5 accent-sky-600"
                      />
                      <div className="min-w-0">
                        <div className="truncate text-xs font-semibold text-slate-900">
                          {f.filename}
                        </div>
                        <div className="mt-1 flex flex-wrap gap-1.5">
                          <span className="rounded bg-sky-100 px-1.5 py-0.5 text-[10px] font-medium text-sky-800">
                            {f.row_count.toLocaleString()} rows
                          </span>
                          <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
                            {f.sheet_count} {f.sheet_count === 1 ? "sheet" : "sheets"}
                          </span>
                        </div>
                      </div>
                    </label>
                    <div className="flex items-center gap-0.5">
                      <button
                        type="button"
                        onClick={() => setExpandedFileId(expanded ? null : f.id)}
                        className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 cursor-pointer"
                        title="Inspect columns"
                      >
                        {expanded ? (
                          <ChevronDown className="h-3.5 w-3.5" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5" />
                        )}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDelete(f.id)}
                        className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 cursor-pointer"
                        title="Remove dataset"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  {expanded && (
                    <div className="border-t border-slate-200/80 bg-white/80 px-3 py-2 text-[11px]">
                      {f.units.map((u) => (
                        <div key={u.table_name} className="mb-2 last:mb-0">
                          {u.sheet_name && (
                            <div className="mb-1 font-semibold text-teal-700">
                              Sheet: {u.sheet_name}
                            </div>
                          )}
                          <div className="flex flex-wrap gap-1">
                            {u.profile.columns.map((c) => (
                              <span
                                key={c.name}
                                className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[10px] text-slate-700"
                              >
                                {c.name}
                              </span>
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>

        <div className="border-t border-slate-200 bg-slate-50/70 p-3">
          <button
            type="button"
            onClick={handleReset}
            className="flex w-full items-center justify-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-900 cursor-pointer"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            New Analysis Session
          </button>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="relative flex min-w-0 flex-1 flex-col">
        {dragging && (
          <div className="pointer-events-none absolute inset-4 z-20 flex items-center justify-center rounded-xl border-2 border-dashed border-sky-500 bg-sky-50/90">
            <div className="text-center">
              <UploadCloud className="mx-auto mb-2 h-10 w-10 text-sky-600" />
              <div className="text-sm font-semibold text-sky-900">Drop CSV or Excel files to upload</div>
            </div>
          </div>
        )}

        <div className="flex-1 overflow-y-auto p-5 sm:p-6">
          <div className="mx-auto max-w-4xl space-y-5">
            {/* Compact Multi-Color KPI Strip */}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-2xs">
                <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-500">
                  <FileSpreadsheet className="h-3.5 w-3.5 text-sky-600" />
                  Loaded Files
                </div>
                <div className="mt-1 text-xl font-bold text-slate-900">{files.length}</div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-2xs">
                <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-500">
                  <Table2 className="h-3.5 w-3.5 text-emerald-600" />
                  Total Rows
                </div>
                <div className="mt-1 text-xl font-bold text-slate-900">
                  {totalRows.toLocaleString()}
                </div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-2xs">
                <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-500">
                  <Layers className="h-3.5 w-3.5 text-amber-600" />
                  Active Sheets
                </div>
                <div className="mt-1 text-xl font-bold text-slate-900">{totalSheets}</div>
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-2xs">
                <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-500">
                  <GitMerge className="h-3.5 w-3.5 text-teal-600" />
                  Queries Run
                </div>
                <div className="mt-1 text-xl font-bold text-slate-900">{thread.length}</div>
              </div>
            </div>

            {thread.length === 0 ? (
              <div className="rounded-xl border border-slate-200 bg-white p-7 shadow-xs">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <h2 className="text-lg font-semibold text-slate-900">
                      Query & Explore Your Data
                    </h2>
                    <p className="mt-1 text-sm text-slate-600">
                      Click the <strong>+</strong> button below (or drag & drop files anywhere) to
                      load CSV or multi-sheet Excel workbooks. Ask plain-English questions, join
                      across sheets, export CSVs, or send findings straight to Document Studio.
                    </p>
                  </div>
                </div>

                <div className="mt-5 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  {[
                    {
                      text: "Summarize my uploaded datasets",
                      tag: "Instant Summary",
                      color: "bg-sky-50 text-sky-700 border-sky-200",
                    },
                    {
                      text: "What are the column names?",
                      tag: "Schema View",
                      color: "bg-teal-50 text-teal-700 border-teal-200",
                    },
                    {
                      text: "Show top 10 records sorted by highest value",
                      tag: "Ranking",
                      color: "bg-amber-50 text-amber-700 border-amber-200",
                    },
                    {
                      text: "Calculate totals and averages grouped by category",
                      tag: "Aggregation",
                      color: "bg-emerald-50 text-emerald-700 border-emerald-200",
                    },
                  ].map((sample) => (
                    <button
                      key={sample.text}
                      type="button"
                      onClick={() => handleAsk(sample.text)}
                      className="group flex flex-col items-start gap-1.5 rounded-lg border border-slate-200 bg-slate-50/60 p-3.5 text-left transition-all hover:border-sky-400 hover:bg-white hover:shadow-xs cursor-pointer"
                    >
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${sample.color}`}
                      >
                        {sample.tag}
                      </span>
                      <span className="text-xs font-medium text-slate-800 group-hover:text-sky-700">
                        {sample.text}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              thread.map((item) => (
                <div key={item.id} className="space-y-3">
                  {/* Query Header Strip */}
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-sky-200 bg-sky-50/70 px-4 py-2.5">
                    <span className="text-sm font-semibold text-slate-900">{item.question}</span>
                    {item.result && (
                      <div className="flex items-center gap-2 text-[11px]">
                        <span
                          className={`rounded-full px-2.5 py-0.5 font-semibold ${
                            item.result.context_mode === "RELATED"
                              ? "bg-amber-100 text-amber-800"
                              : "bg-sky-100 text-sky-800"
                          }`}
                        >
                          {item.result.context_mode === "RELATED" ? "Follow-up" : "New Query"}
                        </span>
                        <span className="font-mono text-slate-500">{item.result.latency_ms} ms</span>
                      </div>
                    )}
                  </div>

                  {/* Result Card */}
                  {item.loading ? (
                    <div className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-white p-5 text-xs font-medium text-slate-600 shadow-2xs">
                      <Loader2 className="h-4 w-4 animate-spin text-sky-600" />
                      Running query and preparing visual summary...
                    </div>
                  ) : item.result ? (
                    <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
                      <p className="text-sm leading-relaxed text-slate-800">
                        {item.result.answer}
                      </p>

                      {item.result.join_paths.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                          <span className="font-semibold text-slate-600">Validated Joins:</span>
                          {item.result.join_paths.map((jp, i) => (
                            <span
                              key={i}
                              className="rounded-md bg-emerald-50 px-2 py-0.5 font-mono text-emerald-700 ring-1 ring-emerald-200"
                            >
                              {jp}
                            </span>
                          ))}
                        </div>
                      )}

                      {item.result.chart_spec && <DataChart spec={item.result.chart_spec} />}

                      {item.result.columns.length > 0 && item.result.rows.length > 0 && (
                        <div className="space-y-2.5">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-600">
                              {item.result.row_count.toLocaleString()} row(s)
                            </span>
                            <div className="flex items-center gap-2">
                              <button
                                type="button"
                                onClick={() => exportCsv(item.result!.columns, item.result!.rows)}
                                className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
                              >
                                <Download className="h-3.5 w-3.5 text-sky-600" />
                                Export CSV
                              </button>
                              <button
                                type="button"
                                onClick={() => onSendToStudio(buildStudioBrief(item))}
                                className="inline-flex items-center gap-1.5 rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white shadow-2xs hover:bg-emerald-700 cursor-pointer"
                              >
                                <Presentation className="h-3.5 w-3.5" />
                                Send to Document Studio
                              </button>
                            </div>
                          </div>

                          <div className="overflow-x-auto rounded-lg border border-slate-200">
                            <table className="w-full text-left text-xs">
                              <thead className="border-b border-slate-200 bg-slate-50 text-slate-600">
                                <tr>
                                  {item.result.columns.map((c) => (
                                    <th key={c} className="whitespace-nowrap px-3.5 py-2.5 font-semibold">
                                      {c}
                                    </th>
                                  ))}
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-slate-100">
                                {item.result.rows.slice(0, 50).map((row, idx) => (
                                  <tr key={idx} className="hover:bg-sky-50/40">
                                    {item.result!.columns.map((c) => (
                                      <td key={c} className="whitespace-nowrap px-3.5 py-2 text-slate-800">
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
        <div className="border-t border-slate-200 bg-white px-4 py-3.5 shadow-[0_-2px_10px_rgba(15,23,42,0.03)]">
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
              className="flex items-center gap-2.5"
            >
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={uploading}
                title="Upload CSV or Excel file"
                className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg border border-sky-200 bg-sky-50 text-sky-700 transition-colors hover:bg-sky-100 cursor-pointer disabled:opacity-50"
              >
                {uploading ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Plus className="h-5 w-5" />
                )}
              </button>

              <input
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder={
                  files.length > 0
                    ? `Ask a question across ${selectedIds.length || files.length} selected dataset(s)...`
                    : "Click + to upload a CSV or Excel workbook, then ask your question..."
                }
                className="h-11 flex-1 rounded-lg border border-slate-200 bg-slate-50/50 px-4 text-sm text-slate-900 placeholder:text-slate-400 focus:border-sky-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-sky-500/15"
              />

              <button
                type="submit"
                disabled={!question.trim()}
                className="inline-flex h-11 items-center gap-2 rounded-lg bg-sky-600 px-5 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-sky-700 disabled:opacity-50 cursor-pointer"
              >
                <Send className="h-4 w-4" />
                Run
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
}
