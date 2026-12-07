"use client";

import { motion } from "framer-motion";
import {
  CheckCircle2,
  Download,
  FileCheck2,
  FilePlus2,
  FileText,
  Layers,
  Loader2,
  Pencil,
  Presentation,
  ShieldCheck,
  UploadCloud,
  X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { type StudioJob, workspaceApi } from "@/lib/api";

const WORKFLOWS = [
  {
    id: "create_pptx",
    label: "Create Branded Deck",
    badge: "PPTX",
    desc: "Build a 16:9 presentation with varied layouts, OPC repair & brand compliance.",
    icon: Presentation,
    bar: "bg-emerald-500",
    soft: "bg-emerald-50/70 border-emerald-300",
    iconColor: "text-emerald-600",
    pill: "bg-emerald-100 text-emerald-800",
    btn: "bg-emerald-600 hover:bg-emerald-700",
    primaryLabel: "Optional source document (.md, .txt, .docx, .csv)",
    primaryAccept: ".md,.txt,.docx,.csv",
    needsPrimary: false,
    needsExtras: false,
  },
  {
    id: "impersonate_pptx",
    label: "Template Impersonator",
    badge: "PPTX",
    desc: "Match an uploaded .pptx template's design and populate it with new content.",
    icon: Layers,
    bar: "bg-amber-500",
    soft: "bg-amber-50/70 border-amber-300",
    iconColor: "text-amber-600",
    pill: "bg-amber-100 text-amber-800",
    btn: "bg-amber-600 hover:bg-amber-700",
    primaryLabel: "Template Presentation (.pptx) *",
    primaryAccept: ".pptx",
    needsPrimary: true,
    needsExtras: true,
    extraLabel: "Optional source content (.md, .txt, .docx, .csv)",
    extraAccept: ".md,.txt,.docx,.csv",
  },
  {
    id: "edit_pptx",
    label: "Edit Existing Deck",
    badge: "PPTX",
    desc: "Update specific slide numbers or append new slides to an existing deck.",
    icon: Pencil,
    bar: "bg-teal-500",
    soft: "bg-teal-50/70 border-teal-300",
    iconColor: "text-teal-600",
    pill: "bg-teal-100 text-teal-800",
    btn: "bg-teal-600 hover:bg-teal-700",
    primaryLabel: "Existing Deck to Edit (.pptx) *",
    primaryAccept: ".pptx",
    needsPrimary: true,
    needsExtras: false,
  },
  {
    id: "append_pptx",
    label: "Append / Merge Decks",
    badge: "PPTX",
    desc: "Combine a base deck with one or more part decks cleanly in sequence.",
    icon: FilePlus2,
    bar: "bg-orange-500",
    soft: "bg-orange-50/70 border-orange-300",
    iconColor: "text-orange-600",
    pill: "bg-orange-100 text-orange-800",
    btn: "bg-orange-600 hover:bg-orange-700",
    primaryLabel: "Base Deck (.pptx) *",
    primaryAccept: ".pptx",
    needsPrimary: true,
    needsExtras: true,
    extraLabel: "Part Decks to Append (.pptx, 1 or more) *",
    extraAccept: ".pptx",
  },
  {
    id: "create_docx",
    label: "Executive Report",
    badge: "DOCX",
    desc: "Generate a structured Word report with Table of Contents, callouts & tables.",
    icon: FileText,
    bar: "bg-sky-500",
    soft: "bg-sky-50/70 border-sky-300",
    iconColor: "text-sky-600",
    pill: "bg-sky-100 text-sky-800",
    btn: "bg-sky-600 hover:bg-sky-700",
    primaryLabel: "Optional source document (.md, .txt, .docx, .csv)",
    primaryAccept: ".md,.txt,.docx,.csv",
    needsPrimary: false,
    needsExtras: false,
  },
];

const SAMPLE_BRIEFS = [
  {
    label: "Q4 Performance Review",
    text: "## Q4 Executive Performance Review\n- Total revenue grew 18.4% YoY to $42.6M led by Enterprise EMEA.\n- Operating margin expanded 240 bps through cloud infrastructure optimization.\n\n## Workforce & Retention\n- Overall attrition declined from 16.2% to 11.4% following compensation adjustments.\n- Engineering and Sales headcount reached 94% of FY26 plan.\n\n## Q1 Strategic Priorities\n- Launch APAC partner channel in February.\n- Complete ERP finance consolidation across 4 regional entities.",
  },
  {
    label: "Cost Optimization Plan",
    text: "## Cloud & Vendor Cost Optimization\n- Identified $1.8M in annualized savings across duplicate SaaS contracts.\n- Reserved compute commitments reduce cloud burn by 22%.\n\n## Implementation Roadmap\n- Phase 1 (30 days): License audit & immediate vendor consolidation.\n- Phase 2 (60 days): Automated spend alerts per cost center.\n- Phase 3 (90 days): Quarterly executive variance review.",
  },
];

export function StudioWorkspace({ initialBrief }: { initialBrief: string }) {
  const primaryRef = useRef<HTMLInputElement | null>(null);
  const extraRef = useRef<HTMLInputElement | null>(null);
  const [workflow, setWorkflow] = useState("create_pptx");
  const [prompt, setPrompt] = useState(initialBrief);
  const [primaryFile, setPrimaryFile] = useState<File | null>(null);
  const [extraFiles, setExtraFiles] = useState<File[]>([]);
  const [running, setRunning] = useState(false);
  const [jobs, setJobs] = useState<StudioJob[]>([]);

  useEffect(() => {
    if (initialBrief) setPrompt(initialBrief);
  }, [initialBrief]);

  async function refreshJobs() {
    try {
      setJobs(await workspaceApi.listStudioJobs());
    } catch {
      // ignore if starting
    }
  }

  useEffect(() => {
    refreshJobs();
  }, []);

  const activeWf = WORKFLOWS.find((w) => w.id === workflow) ?? WORKFLOWS[0];

  async function handleRun(e: React.FormEvent) {
    e.preventDefault();
    if (activeWf.needsPrimary && !primaryFile) {
      toast.error(`Please select: ${activeWf.primaryLabel}`);
      return;
    }
    if (workflow === "append_pptx" && extraFiles.length === 0) {
      toast.error("Select at least one part .pptx deck to append.");
      return;
    }
    setRunning(true);
    try {
      const job = await workspaceApi.runStudioWorkflow({
        workflow,
        prompt: prompt.trim() || "Executive presentation",
        primaryFile,
        extraFiles,
      });
      setJobs((prev) => [job, ...prev]);
      toast.success(`Generated ${job.filename}`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Document generation failed");
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="mx-auto max-w-[1360px] space-y-6 px-5 py-7 sm:px-8">
      {/* Studio Heading */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-slate-900">
            Office Document Studio
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Create, impersonate, edit, or merge branded PowerPoint decks and executive Word reports
            with automated quality gates.
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs text-slate-500">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 font-semibold text-emerald-700">
            <ShieldCheck className="h-3.5 w-3.5" />
            Brand + Layout + OPC Repair Active
          </span>
        </div>
      </div>

      {/* Horizontal 5-Workflow Selector Strip */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {WORKFLOWS.map((wf) => {
          const Icon = wf.icon;
          const selected = workflow === wf.id;
          return (
            <button
              key={wf.id}
              type="button"
              onClick={() => {
                setWorkflow(wf.id);
                setPrimaryFile(null);
                setExtraFiles([]);
              }}
              className={`group relative overflow-hidden rounded-2xl border p-4 text-left transition-all cursor-pointer ${
                selected
                  ? `${wf.soft} shadow-sm`
                  : "border-slate-200/80 bg-white hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-xs"
              }`}
            >
              <span className={`absolute inset-x-0 top-0 h-1 ${selected ? wf.bar : "bg-transparent"}`} />
              <div className="flex items-center justify-between">
                <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-white shadow-2xs ring-1 ring-slate-200/80">
                  <Icon className={`h-4 w-4 ${wf.iconColor}`} />
                </div>
                <span className={`rounded-md px-2 py-0.5 text-[10px] font-bold ${wf.pill}`}>
                  {wf.badge}
                </span>
              </div>
              <div className="mt-3 font-display text-xs font-bold text-slate-900">{wf.label}</div>
              <p className="mt-1 text-[11px] leading-relaxed text-slate-500">{wf.desc}</p>
            </button>
          );
        })}
      </div>

      {/* Main 2-Column Studio Canvas */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left Composer (7 cols) */}
        <form
          onSubmit={handleRun}
          className="card-elevated space-y-5 rounded-2xl p-6 lg:col-span-7"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-4">
            <div>
              <h2 className="font-display text-base font-bold text-slate-900">
                {activeWf.label}
              </h2>
              <p className="text-xs text-slate-500">{activeWf.desc}</p>
            </div>
            <span className={`rounded-full px-3 py-1 text-[11px] font-bold ${activeWf.pill}`}>
              {activeWf.badge} Output
            </span>
          </div>

          {/* Primary File Dropzone */}
          <div>
            <label className="mb-1.5 block text-xs font-semibold text-slate-700">
              {activeWf.primaryLabel}
            </label>
            <input
              ref={primaryRef}
              type="file"
              accept={activeWf.primaryAccept}
              className="hidden"
              onChange={(e) => setPrimaryFile(e.target.files?.[0] ?? null)}
            />
            {primaryFile ? (
              <div className="flex items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-3 text-xs">
                <div className="flex items-center gap-2.5 font-semibold text-emerald-950">
                  <FileCheck2 className="h-4 w-4 text-emerald-600" />
                  <span className="truncate">{primaryFile.name}</span>
                  <span className="font-mono text-[11px] text-emerald-700">
                    {(primaryFile.size / 1024).toFixed(1)} KB
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setPrimaryFile(null);
                    if (primaryRef.current) primaryRef.current.value = "";
                  }}
                  className="rounded-md p-1 text-emerald-700 hover:bg-emerald-100 cursor-pointer"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => primaryRef.current?.click()}
                className="flex w-full items-center justify-center gap-2.5 rounded-xl border-2 border-dashed border-slate-200 bg-slate-50/60 px-4 py-4 text-xs font-semibold text-slate-600 transition-colors hover:border-slate-400 hover:bg-slate-100/70 cursor-pointer"
              >
                <UploadCloud className="h-4 w-4 text-slate-500" />
                Choose file ({activeWf.primaryAccept})
              </button>
            )}
          </div>

          {/* Extra Files Dropzone */}
          {activeWf.needsExtras && (
            <div>
              <label className="mb-1.5 block text-xs font-semibold text-slate-700">
                {activeWf.extraLabel}
              </label>
              <input
                ref={extraRef}
                type="file"
                accept={activeWf.extraAccept}
                multiple
                className="hidden"
                onChange={(e) => setExtraFiles(Array.from(e.target.files ?? []))}
              />
              <button
                type="button"
                onClick={() => extraRef.current?.click()}
                className="flex w-full items-center justify-center gap-2.5 rounded-xl border-2 border-dashed border-slate-200 bg-slate-50/60 px-4 py-4 text-xs font-semibold text-slate-600 transition-colors hover:border-slate-400 hover:bg-slate-100/70 cursor-pointer"
              >
                <UploadCloud className="h-4 w-4 text-slate-500" />
                {extraFiles.length > 0
                  ? `${extraFiles.length} file(s): ${extraFiles.map((f) => f.name).join(", ")}`
                  : `Choose file(s) (${activeWf.extraAccept})`}
              </button>
            </div>
          )}

          {/* Content Brief Editor + Quick Sample Chips */}
          {workflow !== "append_pptx" && (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="text-xs font-semibold text-slate-700">
                  {workflow === "edit_pptx"
                    ? "Slide Edit Instructions"
                    : "Brief, Bullet Points, or Markdown Outline"}
                </label>
                {workflow !== "edit_pptx" && (
                  <div className="flex items-center gap-1.5">
                    <span className="text-[11px] text-slate-400">Sample:</span>
                    {SAMPLE_BRIEFS.map((s) => (
                      <button
                        key={s.label}
                        type="button"
                        onClick={() => setPrompt(s.text)}
                        className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[11px] font-medium text-slate-600 transition-colors hover:border-slate-300 hover:bg-white hover:text-slate-900 cursor-pointer"
                      >
                        {s.label}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <textarea
                rows={7}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="Write or paste your Markdown sections, or send analysis results from the Data Analysis tab..."
                className="w-full rounded-xl border border-slate-200 bg-slate-50/40 p-4 text-sm leading-relaxed text-slate-900 placeholder:text-slate-400 focus:border-slate-400 focus:bg-white focus:outline-none focus:ring-2 focus:ring-slate-900/5"
              />
            </div>
          )}

          <div className="flex items-center justify-between pt-1">
            <span className="text-[11px] text-slate-400">
              Output is validated before download
            </span>
            <button
              type="submit"
              disabled={running}
              className={`inline-flex items-center gap-2 rounded-xl px-5 py-2.5 text-xs font-semibold text-white shadow-sm transition-all disabled:opacity-50 cursor-pointer ${activeWf.btn}`}
            >
              {running ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <ShieldCheck className="h-4 w-4" />
              )}
              {running ? "Building & Validating..." : `Generate ${activeWf.badge}`}
            </button>
          </div>
        </form>

        {/* Right Output Shelf (5 cols) */}
        <div className="card-elevated rounded-2xl p-6 lg:col-span-5">
          <div className="flex items-center justify-between border-b border-slate-100 pb-4">
            <div>
              <h2 className="font-display text-base font-bold text-slate-900">
                Generated Documents
              </h2>
              <p className="text-xs text-slate-500">Ready for immediate download</p>
            </div>
            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-mono text-xs font-semibold text-slate-700 tabular-nums">
              {jobs.length}
            </span>
          </div>

          <div className="mt-4 space-y-3">
            {jobs.length === 0 ? (
              <div className="flex flex-col items-center justify-center rounded-2xl border-2 border-dashed border-slate-200 bg-slate-50/50 px-6 py-12 text-center">
                <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-white text-slate-400 shadow-2xs ring-1 ring-slate-200">
                  <Presentation className="h-6 w-6" />
                </div>
                <div className="text-xs font-bold text-slate-800">Your output shelf is empty</div>
                <p className="mt-1 max-w-xs text-[11px] leading-relaxed text-slate-500">
                  Pick a sample brief on the left or upload a template to generate your first
                  validated deck or Word report.
                </p>
              </div>
            ) : (
              jobs.map((job) => {
                const isPptx = job.file_type === "pptx";
                const checks = job.checks as Record<string, { status?: string; slides_kept?: number }>;
                return (
                  <motion.div
                    key={job.id}
                    initial={{ opacity: 0, y: 6 }}
                    animate={{ opacity: 1, y: 0 }}
                    className="rounded-xl border border-slate-200/90 bg-slate-50/60 p-4 transition-all hover:border-slate-300 hover:bg-white hover:shadow-2xs"
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex min-w-0 items-start gap-3">
                        <div
                          className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${
                            isPptx
                              ? "bg-emerald-100 text-emerald-700"
                              : "bg-sky-100 text-sky-700"
                          }`}
                        >
                          {isPptx ? (
                            <Presentation className="h-5 w-5" />
                          ) : (
                            <FileText className="h-5 w-5" />
                          )}
                        </div>
                        <div className="min-w-0">
                          <div className="truncate text-xs font-bold text-slate-900">
                            {job.filename}
                          </div>
                          <div className="mt-0.5 line-clamp-2 text-[11px] text-slate-500">
                            {job.prompt}
                          </div>
                        </div>
                      </div>

                      <a
                        href={workspaceApi.downloadUrl(job.id)}
                        className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-slate-800"
                      >
                        <Download className="h-3.5 w-3.5" />
                        Download
                      </a>
                    </div>

                    <div className="mt-3 flex flex-wrap gap-1.5 border-t border-slate-200/70 pt-2.5 text-[11px]">
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 font-semibold text-emerald-700 ring-1 ring-emerald-200">
                        <CheckCircle2 className="h-3 w-3" />
                        {job.file_type.toUpperCase()} Validated
                      </span>
                      {checks?.brand_gate?.status === "passed" && (
                        <span className="rounded-full bg-teal-50 px-2.5 py-0.5 font-semibold text-teal-700 ring-1 ring-teal-200">
                          Brand Gate Passed
                        </span>
                      )}
                      {typeof checks?.opc_repair?.slides_kept === "number" && (
                        <span className="rounded-full bg-sky-50 px-2.5 py-0.5 font-mono text-[10px] font-semibold text-sky-700 ring-1 ring-sky-200">
                          {checks.opc_repair.slides_kept} slides
                        </span>
                      )}
                    </div>
                  </motion.div>
                );
              })
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
