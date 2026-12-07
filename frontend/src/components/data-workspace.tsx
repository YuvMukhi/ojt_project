"use client";

import { motion } from "framer-motion";
import {
  ArrowRight,
  BarChart2,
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

function dtypeDot(dtype: string): string {
  const d = dtype.toLowerCase();
  if (d.includes("int") || d.includes("float") || d.includes("num")) return "bg-sky-500";
  if (d.includes("date") || d.includes("time")) return "bg-teal-500";
  return "bg-amber-500";
}

function ResultCard({
  item,
  onSendToStudio,
}: {
  item: ThreadItem;
  onSendToStudio: (brief: string) => void;
}) {
  const [view, setView] = useState<"all" | "table" | "sql">("all");
  const res = item.result;

  function buildBrief(): string {
    if (!res) return item.question;
    const previewRows = res.rows
      .slice(0, 8)
      .map((r) => res.columns.map((c) => `${c}: ${r[c]}`).join(" | "))
      .join("\n");
    return `## ${item.question}\n${res.answer}\n\n## Supporting Data\n${previewRows}`;
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.22 }}
      className="card-elevated overflow-hidden rounded-2xl"
    >
      {/* Card Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 bg-slate-50/70 px-5 py-3.5">
        <div className="flex items-center gap-2.5">
          <span className="h-2.5 w-2.5 rounded-full bg-sky-600" />
          <h3 className="font-display text-sm font-semibold text-slate-900">{item.question}</h3>
        </div>
        {res && (
          <div className="flex items-center gap-2 text-[11px]">
            <span
              className={`rounded-full px-2.5 py-0.5 font-semibold ${
                res.context_mode === "RELATED"
                  ? "bg-amber-100 text-amber-800"
                  : "bg-sky-100 text-sky-800"
              }`}
            >
              {res.context_mode === "RELATED" ? "Follow-up" : "Standalone"}
            </span>
            <span className="font-mono text-slate-400 tabular-nums">{res.latency_ms} ms</span>
          </div>
        )}
      </div>

      {/* Body */}
      <div className="p-5 sm:p-6">
        {item.loading ? (
          <div className="flex items-center gap-3 py-4 text-sm text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin text-sky-600" />
            <span>Analyzing datasets and generating visual output...</span>
          </div>
        ) : res ? (
          <div className="space-y-5">
            <p className="text-[14px] leading-relaxed text-slate-700">{res.answer}</p>

            {res.join_paths.length > 0 && (
              <div className="flex flex-wrap items-center gap-2 rounded-xl border border-emerald-200/80 bg-emerald-50/60 px-3.5 py-2 text-xs">
                <GitMerge className="h-3.5 w-3.5 text-emerald-700" />
                <span className="font-semibold text-emerald-900">Validated Join:</span>
                {res.join_paths.map((jp, i) => (
                  <span
                    key={i}
                    className="rounded-md bg-white px-2 py-0.5 font-mono text-[11px] text-emerald-800 ring-1 ring-emerald-200"
                  >
                    {jp}
                  </span>
                ))}
              </div>
            )}

            {/* Action & View Bar */}
            {(res.columns.length > 0 || res.sql) && (
              <div className="flex flex-wrap items-center justify-between gap-3 border-y border-slate-100 py-2.5">
                <div className="flex items-center gap-1 rounded-lg bg-slate-100 p-0.5 text-xs">
                  <button
                    type="button"
                    onClick={() => setView("all")}
                    className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-colors cursor-pointer ${
                      view === "all" ? "bg-white text-slate-900 shadow-2xs" : "text-slate-500 hover:text-slate-800"
                    }`}
                  >
                    <BarChart2 className="h-3.5 w-3.5" />
                    Overview
                  </button>
                  {res.columns.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setView("table")}
                      className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-colors cursor-pointer ${
                        view === "table" ? "bg-white text-slate-900 shadow-2xs" : "text-slate-500 hover:text-slate-800"
                      }`}
                    >
                      <Table2 className="h-3.5 w-3.5" />
                      Table ({res.row_count})
                    </button>
                  )}
                  {res.sql && (
                    <button
                      type="button"
                      onClick={() => setView("sql")}
                      className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-medium transition-colors cursor-pointer ${
                        view === "sql" ? "bg-white text-slate-900 shadow-2xs" : "text-slate-500 hover:text-slate-800"
                      }`}
                    >
                      <Code2 className="h-3.5 w-3.5" />
                      SQL
                    </button>
                  )}
                </div>

                {res.columns.length > 0 && res.rows.length > 0 && (
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => exportCsv(res.columns, res.rows)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition-colors hover:bg-slate-50 cursor-pointer"
                    >
                      <Download className="h-3.5 w-3.5 text-sky-600" />
                      Export CSV
                    </button>
                    <button
                      type="button"
                      onClick={() => onSendToStudio(buildBrief())}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white shadow-xs transition-colors hover:bg-emerald-700 cursor-pointer"
                    >
                      <Presentation className="h-3.5 w-3.5" />
                      Build Deck from This
                    </button>
                  </div>
                )}
              </div>
            )}

            {/* Visuals */}
            {view === "all" && res.chart_spec && <DataChart spec={res.chart_spec} />}

            {/* Data Table */}
            {(view === "all" || view === "table") && res.columns.length > 0 && res.rows.length > 0 && (
              <div className="max-h-96 overflow-auto rounded-xl border border-slate-200/90">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 z-10 border-b border-slate-200 bg-slate-50/95 text-[11px] font-semibold uppercase tracking-wider text-slate-500 backdrop-blur">
                    <tr>
                      {res.columns.map((c) => (
                        <th key={c} className="whitespace-nowrap px-4 py-2.5">
                          {c}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {res.rows.slice(0, 100).map((row, idx) => (
                      <tr key={idx} className="transition-colors hover:bg-sky-50/40">
                        {res.columns.map((c) => {
                          const val = row[c];
                          const isNumeric = typeof val === "number";
                          return (
                            <td
                              key={c}
                              className={`whitespace-nowrap px-4 py-2.5 text-slate-800 ${
                                isNumeric ? "font-mono tabular-nums text-slate-900" : ""
                              }`}
                            >
                              {val === null || val === undefined ? "—" : String(val)}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {/* SQL Tab */}
            {view === "sql" && res.sql && (
              <pre className="overflow-x-auto rounded-xl bg-slate-900 p-4 text-xs font-mono leading-relaxed text-sky-100">
                {res.sql}
              </pre>
            )}
          </div>
        ) : null}
      </div>
    </motion.div>
  );
}

export function DataWorkspace({
  onSendToStudio,
}: {
  onSendToStudio: (briefText: string) => void;
}) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const scrollEndRef = useRef<HTMLDivElement | null>(null);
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

  useEffect(() => {
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [thread.length]);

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
    toast.success("Session cleared");
  }

  const totalRows = files.reduce((acc, f) => acc + f.row_count, 0);
  const totalSheets = files.reduce((acc, f) => acc + f.sheet_count, 0);

  return (
    <div
      className="mx-auto flex h-[calc(100vh-4rem)] max-w-[1600px]"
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
      {/* Left Dataset Explorer Rail */}
      <aside className="hidden w-80 shrink-0 flex-col border-r border-slate-200/80 bg-white/90 backdrop-blur md:flex">
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
          <div className="flex items-center gap-2">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-sky-50 text-sky-600">
              <Database className="h-4 w-4" />
            </div>
            <div>
              <div className="text-xs font-bold text-slate-900">Data Sources</div>
              <div className="text-[11px] text-slate-400">
                {files.length} file{files.length === 1 ? "" : "s"} • {totalRows.toLocaleString()} rows
              </div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading}
            className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-2.5 py-1.5 text-xs font-semibold text-white shadow-xs transition-colors hover:bg-slate-800 cursor-pointer"
          >
            <Plus className="h-3.5 w-3.5" />
            Add
          </button>
        </div>

        <div className="flex-1 space-y-2.5 overflow-y-auto p-4">
          {files.length === 0 ? (
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              className="group flex w-full flex-col items-center justify-center rounded-2xl border-2 border-dashed border-slate-200 bg-slate-50/70 p-7 text-center transition-all hover:border-sky-400 hover:bg-sky-50/40 cursor-pointer"
            >
              <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-xl bg-white text-sky-600 shadow-xs ring-1 ring-slate-200/80 transition-transform group-hover:scale-105">
                <UploadCloud className="h-5 w-5" />
              </div>
              <span className="text-xs font-semibold text-slate-800">Upload CSV or Excel</span>
              <span className="mt-1 text-[11px] text-slate-500">
                Drag & drop or click to add multi-sheet workbooks
              </span>
            </button>
          ) : (
            files.map((f) => {
              const checked = selectedIds.includes(f.id);
              const expanded = expandedFileId === f.id;
              return (
                <div
                  key={f.id}
                  className={`rounded-xl border transition-all ${
                    checked
                      ? "border-sky-300/90 bg-sky-50/35 shadow-2xs"
                      : "border-slate-200/80 bg-white hover:border-slate-300"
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
                          <span className="rounded-md bg-sky-100/80 px-1.5 py-0.5 font-mono text-[10px] font-medium text-sky-800 tabular-nums">
                            {f.row_count.toLocaleString()} rows
                          </span>
                          <span className="rounded-md bg-amber-100/80 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
                            {f.sheet_count} {f.sheet_count === 1 ? "sheet" : "sheets"}
                          </span>
                        </div>
                      </div>
                    </label>
                    <div className="flex items-center gap-0.5">
                      <button
                        type="button"
                        onClick={() => setExpandedFileId(expanded ? null : f.id)}
                        className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 cursor-pointer"
                        title="View columns"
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
                        className="rounded-md p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600 cursor-pointer"
                        title="Remove"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>

                  {expanded && (
                    <div className="border-t border-slate-100 bg-white/90 px-3 py-2.5 text-[11px]">
                      {f.units.map((u) => (
                        <div key={u.table_name} className="mb-2.5 last:mb-0">
                          {u.sheet_name && (
                            <div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-teal-700">
                              Sheet: {u.sheet_name}
                            </div>
                          )}
                          <div className="flex flex-wrap gap-1">
                            {u.profile.columns.map((c) => (
                              <span
                                key={c.name}
                                className="inline-flex items-center gap-1 rounded-md border border-slate-200/80 bg-slate-50 px-1.5 py-0.5 font-mono text-[10px] text-slate-700"
                              >
                                <span className={`h-1.5 w-1.5 rounded-full ${dtypeDot(c.dtype)}`} />
                                {c.name}
                              </span>
                            ))}
                          </div>
                        </div>
                      ))}
                      <button
                        type="button"
                        onClick={() => handleAsk(`Summarize ${f.filename}`)}
                        className="mt-2 inline-flex items-center gap-1 text-[11px] font-semibold text-sky-700 hover:text-sky-800 cursor-pointer"
                      >
                        Quick summary <ArrowRight className="h-3 w-3" />
                      </button>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>

        <div className="border-t border-slate-100 p-4">
          <button
            type="button"
            onClick={handleReset}
            className="flex w-full items-center justify-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-900 cursor-pointer"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Clear Conversation
          </button>
        </div>
      </aside>

      {/* Main Analysis Canvas */}
      <div className="relative flex min-w-0 flex-1 flex-col">
        {dragging && (
          <div className="pointer-events-none absolute inset-5 z-20 flex items-center justify-center rounded-2xl border-2 border-dashed border-sky-500 bg-sky-50/95 backdrop-blur-xs">
            <div className="text-center">
              <UploadCloud className="mx-auto mb-2 h-11 w-11 text-sky-600" />
              <div className="font-display text-base font-bold text-sky-950">
                Drop CSV or Excel workbooks here
              </div>
              <p className="mt-1 text-xs text-sky-700">Files are profiled automatically</p>
            </div>
          </div>
        )}

        <div className="flex-1 overflow-y-auto px-5 py-6 sm:px-8">
          <div className="mx-auto max-w-4xl space-y-6">
            {thread.length === 0 ? (
              <div className="space-y-6">
                {/* Editorial Welcome Card */}
                <div className="card-elevated overflow-hidden rounded-2xl">
                  <div className="border-b border-slate-100 bg-gradient-to-r from-sky-50/80 via-white to-emerald-50/60 px-7 py-7">
                    <div className="inline-flex items-center gap-2 rounded-full border border-sky-200/80 bg-white px-3 py-1 text-[11px] font-semibold text-sky-700 shadow-2xs">
                      <FileSpreadsheet className="h-3.5 w-3.5" />
                      Interactive Data Analysis
                    </div>
                    <h1 className="mt-3 font-display text-2xl font-bold text-slate-900">
                      Turn raw spreadsheets into clear answers & board-ready decks.
                    </h1>
                    <p className="mt-2 max-w-2xl text-sm leading-relaxed text-slate-600">
                      Load one or more CSV or multi-sheet Excel files using the{" "}
                      <strong className="font-semibold text-slate-900">+</strong> button below. Ask
                      questions in plain English, follow up iteratively, inspect SQL, export CSVs,
                      or push findings straight to Document Studio.
                    </p>

                    {/* 3-Metric Strip */}
                    <div className="mt-6 grid grid-cols-3 gap-3">
                      <div className="rounded-xl border border-slate-200/70 bg-white/90 px-4 py-3">
                        <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-500">
                          <FileSpreadsheet className="h-3.5 w-3.5 text-sky-600" />
                          Loaded Files
                        </div>
                        <div className="mt-1 font-display text-xl font-bold tabular-nums text-slate-900">
                          {files.length}
                        </div>
                      </div>
                      <div className="rounded-xl border border-slate-200/70 bg-white/90 px-4 py-3">
                        <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-500">
                          <Table2 className="h-3.5 w-3.5 text-emerald-600" />
                          Total Rows
                        </div>
                        <div className="mt-1 font-display text-xl font-bold tabular-nums text-slate-900">
                          {totalRows.toLocaleString()}
                        </div>
                      </div>
                      <div className="rounded-xl border border-slate-200/70 bg-white/90 px-4 py-3">
                        <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-500">
                          <Layers className="h-3.5 w-3.5 text-amber-600" />
                          Active Sheets
                        </div>
                        <div className="mt-1 font-display text-xl font-bold tabular-nums text-slate-900">
                          {totalSheets}
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Starter Prompt Cards */}
                  <div className="grid grid-cols-1 gap-3 p-6 sm:grid-cols-2">
                    {[
                      {
                        text: "Summarize my uploaded datasets",
                        tag: "Instant Metadata",
                        accent: "text-sky-700 bg-sky-50 border-sky-200",
                      },
                      {
                        text: "What are the column names?",
                        tag: "Schema Overview",
                        accent: "text-teal-700 bg-teal-50 border-teal-200",
                      },
                      {
                        text: "Show top 10 records sorted by highest value",
                        tag: "Top Performers",
                        accent: "text-amber-700 bg-amber-50 border-amber-200",
                      },
                      {
                        text: "Calculate totals and averages grouped by category",
                        tag: "Breakdown & Chart",
                        accent: "text-emerald-700 bg-emerald-50 border-emerald-200",
                      },
                    ].map((s) => (
                      <button
                        key={s.text}
                        type="button"
                        onClick={() => handleAsk(s.text)}
                        className="group flex flex-col items-start gap-2 rounded-xl border border-slate-200/80 bg-slate-50/50 p-4 text-left transition-all hover:-translate-y-0.5 hover:border-sky-300 hover:bg-white hover:shadow-sm cursor-pointer"
                      >
                        <span
                          className={`rounded-full border px-2.5 py-0.5 text-[10px] font-semibold ${s.accent}`}
                        >
                          {s.tag}
                        </span>
                        <span className="text-xs font-semibold text-slate-800 group-hover:text-sky-700">
                          {s.text}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              <>
                {thread.map((item) => (
                  <ResultCard key={item.id} item={item} onSendToStudio={onSendToStudio} />
                ))}
                <div ref={scrollEndRef} />
              </>
            )}
          </div>
        </div>

        {/* Floating Elevated Composer Dock */}
        <div className="px-5 pb-5 pt-2 sm:px-8">
          <div className="card-elevated mx-auto max-w-4xl rounded-2xl p-2.5">
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv,.xlsx,.xls"
              multiple
              className="hidden"
              onChange={(e) => handleUpload(e.target.files)}
            />

            {files.length > 0 && (
              <div className="mb-2 flex flex-wrap items-center gap-1.5 border-b border-slate-100 px-1.5 pb-2">
                <span className="text-[11px] font-semibold text-slate-400">Scope:</span>
                {files.map((f) => {
                  const active = selectedIds.includes(f.id);
                  return (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() =>
                        setSelectedIds((prev) =>
                          prev.includes(f.id) ? prev.filter((x) => x !== f.id) : [...prev, f.id]
                        )
                      }
                      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium transition-colors cursor-pointer ${
                        active
                          ? "bg-sky-100 text-sky-800 ring-1 ring-sky-300/70"
                          : "bg-slate-100 text-slate-500 hover:text-slate-800"
                      }`}
                    >
                      <FileSpreadsheet className="h-3 w-3" />
                      {f.filename}
                    </button>
                  );
                })}
              </div>
            )}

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
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-slate-200 bg-slate-50 text-slate-700 transition-all hover:border-sky-400 hover:bg-sky-50 hover:text-sky-700 cursor-pointer disabled:opacity-50"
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
                    ? "Ask a question, compare groups, or follow up on the last result..."
                    : "Click + to upload a CSV or Excel file, then ask a question..."
                }
                className="h-10 flex-1 bg-transparent px-2 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none"
              />

              <button
                type="submit"
                disabled={!question.trim()}
                className="inline-flex h-10 items-center gap-2 rounded-xl bg-slate-900 px-4 text-xs font-semibold text-white shadow-xs transition-all hover:bg-sky-700 disabled:opacity-40 cursor-pointer"
              >
                <Send className="h-3.5 w-3.5" />
                Run Query
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
}
