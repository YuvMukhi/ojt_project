"use client";

import { motion } from "framer-motion";
import {
  ArrowUp,
  BarChart2,
  ChevronDown,
  ChevronRight,
  Code2,
  Database,
  Download,
  FileSpreadsheet,
  GitMerge,
  Loader2,
  Plus,
  Presentation,
  RotateCcw,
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
  if (d.includes("int") || d.includes("float") || d.includes("num")) return "bg-plum-600";
  if (d.includes("date") || d.includes("time")) return "bg-moss-600";
  return "bg-gold-500";
}

const STARTERS = [
  {
    text: "Summarize my uploaded datasets",
    hint: "Files, sheets and row counts at a glance",
  },
  {
    text: "What are the column names?",
    hint: "The schema of everything you loaded",
  },
  {
    text: "Show top 10 records sorted by highest value",
    hint: "Your best performers, ranked",
  },
  {
    text: "Calculate totals and averages grouped by category",
    hint: "A breakdown with a chart",
  },
];

function ResultCard({
  item,
  onSendToStudio,
}: {
  item: ThreadItem;
  onSendToStudio: (brief: string) => void;
}) {
  const [view, setView] = useState<"all" | "table" | "sql">("all");
  const res = item.result;
  const failed = res?.status === "error";

  function buildBrief(): string {
    if (!res) return item.question;
    const previewRows = res.rows
      .slice(0, 8)
      .map((r) => res.columns.map((c) => `${c}: ${r[c]}`).join(" | "))
      .join("\n");
    return `## ${item.question}\n${res.answer}\n\n## Supporting Data\n${previewRows}`;
  }

  const tabClass = (active: boolean) =>
    `inline-flex cursor-pointer items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
      active ? "bg-plum-900 text-white" : "text-soft hover:bg-plum-50 hover:text-ink"
    }`;

  return (
    <motion.article
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.22 }}
      className="card-lift overflow-hidden rounded-2xl"
    >
      {/* The question, set like a heading on the page */}
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-5 py-4 sm:px-6">
        <h3 className="max-w-2xl font-display text-lg font-semibold leading-snug text-ink">
          {item.question}
        </h3>
        {res && !failed && (
          <div className="flex items-center gap-2 pt-1 text-xs">
            <span
              className={`rounded-md px-2 py-0.5 font-medium ${
                res.context_mode === "RELATED"
                  ? "bg-gold-100 text-gold-600"
                  : "bg-plum-50 text-plum-700"
              }`}
            >
              {res.context_mode === "RELATED" ? "Follow-up" : "Standalone"}
            </span>
            <span className="font-mono text-muted tabular-nums">{res.latency_ms} ms</span>
          </div>
        )}
      </div>

      <div className="p-5 sm:p-6">
        {item.loading ? (
          <div className="flex items-center gap-3 py-3 text-sm text-soft" role="status">
            <Loader2 className="h-4 w-4 animate-spin text-plum-600" />
            <span>Reading your datasets and building the answer…</span>
          </div>
        ) : res ? (
          <div className="space-y-5">
            <p
              className={`max-w-[70ch] text-[15px] leading-relaxed ${
                failed
                  ? "rounded-lg border-l-4 border-coral-600 bg-coral-100 px-4 py-3 text-coral-700"
                  : "text-soft"
              }`}
            >
              {res.answer}
            </p>

            {res.join_paths.length > 0 && (
              <div className="flex flex-wrap items-center gap-2 rounded-lg bg-moss-100 px-3.5 py-2 text-xs">
                <GitMerge className="h-3.5 w-3.5 text-moss-700" />
                <span className="font-semibold text-moss-700">Validated join</span>
                {res.join_paths.map((jp, i) => (
                  <span
                    key={i}
                    className="rounded bg-white px-2 py-0.5 font-mono text-[11px] text-moss-700"
                  >
                    {jp}
                  </span>
                ))}
              </div>
            )}

            {(res.columns.length > 0 || res.sql) && (
              <div className="flex flex-wrap items-center justify-between gap-3 border-y border-line py-3">
                <div className="flex items-center gap-1" role="tablist" aria-label="Result view">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={view === "all"}
                    onClick={() => setView("all")}
                    className={tabClass(view === "all")}
                  >
                    <BarChart2 className="h-3.5 w-3.5" />
                    Overview
                  </button>
                  {res.columns.length > 0 && (
                    <button
                      type="button"
                      role="tab"
                      aria-selected={view === "table"}
                      onClick={() => setView("table")}
                      className={tabClass(view === "table")}
                    >
                      <Table2 className="h-3.5 w-3.5" />
                      Table ({res.row_count})
                    </button>
                  )}
                  {res.sql && (
                    <button
                      type="button"
                      role="tab"
                      aria-selected={view === "sql"}
                      onClick={() => setView("sql")}
                      className={tabClass(view === "sql")}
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
                      className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-line-strong bg-white px-3 py-1.5 text-xs font-semibold text-ink transition-colors hover:border-plum-600 hover:bg-plum-50"
                    >
                      <Download className="h-3.5 w-3.5 text-plum-600" />
                      Export CSV
                    </button>
                    <button
                      type="button"
                      onClick={() => onSendToStudio(buildBrief())}
                      className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-gold-500 px-3 py-1.5 text-xs font-semibold text-plum-950 transition-colors hover:bg-gold-400"
                    >
                      <Presentation className="h-3.5 w-3.5" />
                      Build deck from this
                    </button>
                  </div>
                )}
              </div>
            )}

            {view === "all" && res.chart_spec && <DataChart spec={res.chart_spec} />}

            {(view === "all" || view === "table") && res.columns.length > 0 && res.rows.length > 0 && (
              <div className="max-h-96 overflow-auto rounded-xl border border-line">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 z-10 bg-plum-900 text-plum-100">
                    <tr>
                      {res.columns.map((c) => (
                        <th key={c} className="whitespace-nowrap px-4 py-2.5 font-semibold">
                          {c}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line bg-white">
                    {res.rows.slice(0, 100).map((row, idx) => (
                      <tr key={idx} className="transition-colors even:bg-plum-50/50 hover:bg-gold-100/60">
                        {res.columns.map((c) => {
                          const val = row[c];
                          const isNumeric = typeof val === "number";
                          return (
                            <td
                              key={c}
                              className={`whitespace-nowrap px-4 py-2.5 ${
                                isNumeric
                                  ? "text-right font-mono tabular-nums text-ink"
                                  : "text-soft"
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

            {view === "sql" && res.sql && (
              <pre className="overflow-x-auto rounded-xl bg-plum-950 p-4 font-mono text-xs leading-relaxed text-gold-200">
                {res.sql}
              </pre>
            )}
          </div>
        ) : null}
      </div>
    </motion.article>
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
      {/* Dataset rail */}
      <aside
        aria-label="Data sources"
        className="hidden w-80 shrink-0 flex-col border-r border-line bg-paper md:flex"
      >
        <div className="flex items-center justify-between border-b border-line px-5 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-plum-100 text-plum-700">
              <Database className="h-4 w-4" />
            </div>
            <div>
              <div className="font-display text-sm font-semibold text-ink">Data sources</div>
              <div className="text-xs text-muted">
                {files.length} file{files.length === 1 ? "" : "s"}, {totalRows.toLocaleString()} rows
              </div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading}
            className="inline-flex cursor-pointer items-center gap-1 rounded-lg bg-plum-900 px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-plum-700 disabled:opacity-60"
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
              className="group flex w-full cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-line-strong bg-plum-50/60 p-7 text-center transition-colors hover:border-plum-600 hover:bg-plum-50"
            >
              <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-xl bg-white text-plum-700 ring-1 ring-line transition-transform group-hover:-translate-y-0.5">
                <UploadCloud className="h-5 w-5" />
              </div>
              <span className="text-sm font-semibold text-ink">Upload CSV or Excel</span>
              <span className="mt-1 text-xs text-muted">
                Drop files here or click to browse. Multi-sheet workbooks work too.
              </span>
            </button>
          ) : (
            files.map((f) => {
              const checked = selectedIds.includes(f.id);
              const expanded = expandedFileId === f.id;
              return (
                <div
                  key={f.id}
                  className={`rounded-xl border transition-colors ${
                    checked
                      ? "border-plum-600 bg-plum-50/70"
                      : "border-line bg-white hover:border-line-strong"
                  }`}
                >
                  <div className="flex items-start justify-between gap-2 p-3">
                    <label className="flex min-w-0 flex-1 cursor-pointer items-start gap-2.5">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setSelectedIds((prev) =>
                            prev.includes(f.id) ? prev.filter((x) => x !== f.id) : [...prev, f.id]
                          )
                        }
                        className="mt-0.5 h-4 w-4 accent-plum-700"
                      />
                      <div className="min-w-0">
                        <div className="truncate text-sm font-semibold text-ink">{f.filename}</div>
                        <div className="mt-1 flex flex-wrap gap-1.5 text-xs text-muted">
                          <span className="font-mono tabular-nums">
                            {f.row_count.toLocaleString()} rows
                          </span>
                          <span aria-hidden>/</span>
                          <span>
                            {f.sheet_count} {f.sheet_count === 1 ? "sheet" : "sheets"}
                          </span>
                        </div>
                      </div>
                    </label>
                    <div className="flex items-center gap-0.5">
                      <button
                        type="button"
                        onClick={() => setExpandedFileId(expanded ? null : f.id)}
                        className="cursor-pointer rounded-md p-1.5 text-muted hover:bg-plum-100 hover:text-plum-800"
                        title="View columns"
                        aria-label="View columns"
                        aria-expanded={expanded}
                      >
                        {expanded ? (
                          <ChevronDown className="h-4 w-4" />
                        ) : (
                          <ChevronRight className="h-4 w-4" />
                        )}
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDelete(f.id)}
                        className="cursor-pointer rounded-md p-1.5 text-muted hover:bg-coral-100 hover:text-coral-700"
                        title="Remove"
                        aria-label={`Remove ${f.filename}`}
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>

                  {expanded && (
                    <div className="border-t border-line bg-white px-3 py-3 text-xs">
                      {f.units.map((u) => (
                        <div key={u.table_name} className="mb-3 last:mb-0">
                          {u.sheet_name && (
                            <div className="mb-1.5 text-xs font-semibold text-plum-700">
                              Sheet: {u.sheet_name}
                            </div>
                          )}
                          <div className="flex flex-wrap gap-1">
                            {u.profile.columns.map((c) => (
                              <span
                                key={c.name}
                                className="inline-flex items-center gap-1.5 rounded border border-line bg-canvas px-1.5 py-0.5 font-mono text-[11px] text-soft"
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
                        className="mt-1 inline-flex cursor-pointer items-center gap-1 text-xs font-semibold text-plum-700 underline decoration-gold-500 decoration-2 underline-offset-4 hover:text-plum-900"
                      >
                        Quick summary
                      </button>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>

        <div className="border-t border-line p-4">
          <button
            type="button"
            onClick={handleReset}
            className="flex w-full cursor-pointer items-center justify-center gap-1.5 rounded-lg border border-line-strong bg-white px-3 py-2 text-xs font-semibold text-soft transition-colors hover:border-plum-600 hover:text-ink"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Clear conversation
          </button>
        </div>
      </aside>

      {/* Analysis canvas */}
      <div className="relative flex min-w-0 flex-1 flex-col">
        {dragging && (
          <div className="pointer-events-none absolute inset-5 z-20 flex items-center justify-center rounded-2xl border-2 border-dashed border-gold-500 bg-plum-950/90 backdrop-blur-xs">
            <div className="text-center">
              <UploadCloud className="mx-auto mb-2 h-11 w-11 text-gold-500" />
              <div className="font-display text-lg font-semibold text-white">
                Drop CSV or Excel workbooks here
              </div>
              <p className="mt-1 text-sm text-plum-200">Each file is profiled as soon as it lands.</p>
            </div>
          </div>
        )}

        <div className="flex-1 overflow-y-auto px-5 py-6 sm:px-8">
          <div className="mx-auto max-w-4xl space-y-6">
            {thread.length === 0 ? (
              <section className="ledger overflow-hidden rounded-2xl border border-line bg-paper">
                <div className="px-6 pb-8 pt-10 sm:px-10">
                  <h1 className="settle max-w-[18ch] font-display text-4xl font-bold leading-[1.05] text-plum-950 sm:text-5xl">
                    Ask your spreadsheets a question.
                  </h1>
                  <p
                    className="settle mt-5 max-w-[56ch] text-[15px] leading-relaxed text-soft"
                    style={{ animationDelay: "90ms" }}
                  >
                    Upload CSV or multi-sheet Excel files, ask in plain English, then follow up. You
                    can read the SQL behind every answer, export the table, or turn the findings
                    into a deck.
                  </p>

                  <dl
                    className="settle mt-7 flex flex-wrap gap-x-10 gap-y-3"
                    style={{ animationDelay: "160ms" }}
                  >
                    {[
                      { label: "Files loaded", value: files.length },
                      { label: "Rows", value: totalRows.toLocaleString() },
                      { label: "Sheets", value: totalSheets },
                    ].map((s) => (
                      <div key={s.label}>
                        <dd className="font-display text-3xl font-bold tabular-nums text-plum-700">
                          {s.value}
                        </dd>
                        <dt className="text-sm text-muted">{s.label}</dt>
                      </div>
                    ))}
                  </dl>
                </div>

                <div className="border-t border-line bg-paper">
                  <h2 className="px-6 pt-5 font-display text-sm font-semibold text-ink sm:px-10">
                    Try one of these
                  </h2>
                  <ul className="mt-2 pb-2">
                    {STARTERS.map((s, i) => (
                      <li key={s.text}>
                        <button
                          type="button"
                          onClick={() => handleAsk(s.text)}
                          className="settle group flex w-full cursor-pointer items-center justify-between gap-4 border-t border-line px-6 py-4 text-left transition-colors first:border-t-0 hover:bg-gold-100/70 sm:px-10"
                          style={{ animationDelay: `${240 + i * 70}ms` }}
                        >
                          <span>
                            <span className="block text-[15px] font-semibold text-ink">{s.text}</span>
                            <span className="mt-0.5 block text-sm text-muted">{s.hint}</span>
                          </span>
                          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-plum-100 text-plum-700 transition-colors group-hover:bg-gold-500 group-hover:text-plum-950">
                            <ArrowUp className="h-4 w-4 rotate-45" />
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              </section>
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

        {/* Composer */}
        <div className="px-5 pb-5 pt-2 sm:px-8">
          <div className="card-lift mx-auto max-w-4xl rounded-2xl p-2.5">
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv,.xlsx,.xls"
              multiple
              className="hidden"
              onChange={(e) => handleUpload(e.target.files)}
            />

            {files.length > 0 && (
              <div className="mb-2 flex flex-wrap items-center gap-1.5 border-b border-line px-1.5 pb-2">
                <span className="text-xs font-medium text-muted">Asking across</span>
                {files.map((f) => {
                  const active = selectedIds.includes(f.id);
                  return (
                    <button
                      key={f.id}
                      type="button"
                      aria-pressed={active}
                      onClick={() =>
                        setSelectedIds((prev) =>
                          prev.includes(f.id) ? prev.filter((x) => x !== f.id) : [...prev, f.id]
                        )
                      }
                      className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium transition-colors ${
                        active
                          ? "bg-plum-900 text-white"
                          : "bg-canvas text-muted line-through decoration-1 hover:text-ink"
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
                aria-label="Upload CSV or Excel file"
                className="flex h-11 w-11 shrink-0 cursor-pointer items-center justify-center rounded-xl border border-line-strong bg-canvas text-plum-800 transition-colors hover:border-plum-600 hover:bg-plum-50 disabled:opacity-50"
              >
                {uploading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-5 w-5" />}
              </button>

              <input
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                aria-label="Your question"
                placeholder={
                  files.length > 0
                    ? "Ask a question, compare groups, or follow up on the last result…"
                    : "Click + to upload a CSV or Excel file, then ask a question…"
                }
                className="h-11 flex-1 bg-transparent px-2 text-[15px] text-ink placeholder:text-muted focus:outline-none"
              />

              <button
                type="submit"
                disabled={!question.trim()}
                className="inline-flex h-11 shrink-0 cursor-pointer items-center gap-2 rounded-xl bg-gold-500 px-3.5 sm:px-5 text-sm font-semibold text-plum-950 transition-colors hover:bg-gold-400 disabled:cursor-not-allowed disabled:bg-plum-100 disabled:text-muted"
              >
                <ArrowUp className="h-4 w-4 sm:hidden" />
                <span className="max-sm:sr-only">Run query</span>
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
}
