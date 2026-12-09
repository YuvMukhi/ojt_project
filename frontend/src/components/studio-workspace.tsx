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
    label: "Create branded deck",
    badge: "PPTX",
    desc: "Build a 16:9 presentation with varied layouts, OPC repair & brand compliance.",
    icon: Presentation,
    primaryLabel: "Source document, optional (.md, .txt, .docx, .csv)",
    primaryAccept: ".md,.txt,.docx,.csv",
    needsPrimary: false,
    needsExtras: false,
  },
  {
    id: "impersonate_pptx",
    label: "Match a template",
    badge: "PPTX",
    desc: "Match an uploaded .pptx template's design and populate it with new content.",
    icon: Layers,
    primaryLabel: "Template presentation (.pptx), required",
    primaryAccept: ".pptx",
    needsPrimary: true,
    needsExtras: true,
    extraLabel: "Source content, optional (.md, .txt, .docx, .csv)",
    extraAccept: ".md,.txt,.docx,.csv",
  },
  {
    id: "edit_pptx",
    label: "Edit an existing deck",
    badge: "PPTX",
    desc: "Update specific slide numbers or append new slides to an existing deck.",
    icon: Pencil,
    primaryLabel: "Deck to edit (.pptx), required",
    primaryAccept: ".pptx",
    needsPrimary: true,
    needsExtras: false,
  },
  {
    id: "append_pptx",
    label: "Merge decks",
    badge: "PPTX",
    desc: "Combine a base deck with one or more part decks cleanly in sequence.",
    icon: FilePlus2,
    primaryLabel: "Base deck (.pptx), required",
    primaryAccept: ".pptx",
    needsPrimary: true,
    needsExtras: true,
    extraLabel: "Decks to append (.pptx, one or more), required",
    extraAccept: ".pptx",
  },
  {
    id: "create_docx",
    label: "Executive report",
    badge: "DOCX",
    desc: "Generate a structured Word report with Table of Contents, callouts & tables.",
    icon: FileText,
    primaryLabel: "Source document, optional (.md, .txt, .docx, .csv)",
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

  const badge = (t: string) =>
    t === "PPTX" ? "bg-coral-100 text-coral-700" : "bg-moss-100 text-moss-700";

  return (
    <div className="mx-auto max-w-[1440px] px-5 py-8 sm:px-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-4xl font-bold leading-tight text-plum-950">
            Document Studio
          </h1>
          <p className="mt-2 max-w-[60ch] text-[15px] leading-relaxed text-soft">
            Build, restyle, edit or merge PowerPoint decks and Word reports. Every file is checked
            for brand, layout and structure before you can download it.
          </p>
        </div>
        <span className="inline-flex items-center gap-2 rounded-lg bg-moss-100 px-3 py-1.5 text-sm font-medium text-moss-700">
          <ShieldCheck className="h-4 w-4" />
          Brand, layout and repair checks on
        </span>
      </div>

      <div className="mt-8 grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Workflow picker */}
        <div className="lg:col-span-3">
          <h2 className="mb-3 font-display text-sm font-semibold text-ink">What do you want to make?</h2>
          <div role="radiogroup" aria-label="Workflow" className="space-y-1.5">
            {WORKFLOWS.map((wf) => {
              const Icon = wf.icon;
              const selected = workflow === wf.id;
              return (
                <button
                  key={wf.id}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  onClick={() => {
                    setWorkflow(wf.id);
                    setPrimaryFile(null);
                    setExtraFiles([]);
                  }}
                  className={`flex w-full cursor-pointer items-start gap-3 rounded-xl border p-3.5 text-left transition-colors ${
                    selected
                      ? "border-plum-900 bg-plum-900 text-white"
                      : "border-line bg-paper hover:border-plum-600 hover:bg-plum-50"
                  }`}
                >
                  <span
                    className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${
                      selected ? "bg-gold-500 text-plum-950" : "bg-plum-100 text-plum-700"
                    }`}
                  >
                    <Icon className="h-4 w-4" />
                  </span>
                  <span className="min-w-0">
                    <span className="flex items-center gap-2">
                      <span className="font-display text-sm font-semibold">{wf.label}</span>
                      <span
                        className={`rounded px-1.5 py-px font-mono text-[10px] font-medium ${
                          selected ? "bg-white/15 text-plum-100" : badge(wf.badge)
                        }`}
                      >
                        {wf.badge}
                      </span>
                    </span>
                    <span
                      className={`mt-1 block text-xs leading-relaxed ${
                        selected ? "text-plum-200" : "text-muted"
                      }`}
                    >
                      {wf.desc}
                    </span>
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Composer */}
        <form onSubmit={handleRun} className="card-lift space-y-5 rounded-2xl p-6 lg:col-span-5">
          <div className="flex flex-wrap items-start justify-between gap-2 border-b border-line pb-4">
            <div>
              <h2 className="font-display text-xl font-semibold text-ink">{activeWf.label}</h2>
              <p className="mt-1 max-w-[46ch] text-sm text-muted">{activeWf.desc}</p>
            </div>
            <span className={`rounded-md px-2.5 py-1 font-mono text-xs font-medium ${badge(activeWf.badge)}`}>
              {activeWf.badge}
            </span>
          </div>

          <div>
            <label className="mb-1.5 block text-sm font-semibold text-ink">{activeWf.primaryLabel}</label>
            <input
              ref={primaryRef}
              type="file"
              accept={activeWf.primaryAccept}
              className="hidden"
              onChange={(e) => setPrimaryFile(e.target.files?.[0] ?? null)}
            />
            {primaryFile ? (
              <div className="flex items-center justify-between rounded-xl border border-moss-600/40 bg-moss-100 px-4 py-3 text-sm">
                <div className="flex min-w-0 items-center gap-2.5 font-medium text-ink">
                  <FileCheck2 className="h-4 w-4 shrink-0 text-moss-600" />
                  <span className="truncate">{primaryFile.name}</span>
                  <span className="shrink-0 font-mono text-xs text-moss-700">
                    {(primaryFile.size / 1024).toFixed(1)} KB
                  </span>
                </div>
                <button
                  type="button"
                  aria-label="Remove file"
                  onClick={() => {
                    setPrimaryFile(null);
                    if (primaryRef.current) primaryRef.current.value = "";
                  }}
                  className="cursor-pointer rounded-md p-1 text-moss-700 hover:bg-white/70"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => primaryRef.current?.click()}
                className="flex w-full cursor-pointer items-center justify-center gap-2.5 rounded-xl border-2 border-dashed border-line-strong bg-plum-50/60 px-4 py-4 text-sm font-medium text-soft transition-colors hover:border-plum-600 hover:bg-plum-50"
              >
                <UploadCloud className="h-4 w-4 text-plum-600" />
                Choose a file ({activeWf.primaryAccept})
              </button>
            )}
          </div>

          {activeWf.needsExtras && (
            <div>
              <label className="mb-1.5 block text-sm font-semibold text-ink">{activeWf.extraLabel}</label>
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
                className="flex w-full cursor-pointer items-center justify-center gap-2.5 rounded-xl border-2 border-dashed border-line-strong bg-plum-50/60 px-4 py-4 text-sm font-medium text-soft transition-colors hover:border-plum-600 hover:bg-plum-50"
              >
                <UploadCloud className="h-4 w-4 shrink-0 text-plum-600" />
                <span className="truncate">
                  {extraFiles.length > 0
                    ? `${extraFiles.length} file(s): ${extraFiles.map((f) => f.name).join(", ")}`
                    : `Choose files (${activeWf.extraAccept})`}
                </span>
              </button>
            </div>
          )}

          {workflow !== "append_pptx" && (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label htmlFor="brief" className="text-sm font-semibold text-ink">
                  {workflow === "edit_pptx" ? "What should change?" : "Brief, bullet points or Markdown outline"}
                </label>
                {workflow !== "edit_pptx" && (
                  <div className="flex items-center gap-1.5">
                    <span className="text-xs text-muted">Start from</span>
                    {SAMPLE_BRIEFS.map((s) => (
                      <button
                        key={s.label}
                        type="button"
                        onClick={() => setPrompt(s.text)}
                        className="cursor-pointer rounded-full border border-line-strong bg-white px-2.5 py-0.5 text-xs font-medium text-soft transition-colors hover:border-gold-500 hover:bg-gold-100 hover:text-ink"
                      >
                        {s.label}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <textarea
                id="brief"
                rows={8}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="Write or paste your Markdown sections, or send results over from Data Analysis…"
                className="w-full rounded-xl border border-line-strong bg-canvas/60 p-4 text-sm leading-relaxed text-ink placeholder:text-muted focus:border-plum-600 focus:bg-white focus:outline-none focus:ring-4 focus:ring-plum-600/10"
              />
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <span className="text-xs text-muted">We validate the file before it appears for download.</span>
            <button
              type="submit"
              disabled={running}
              className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-gold-500 px-5 py-2.5 text-sm font-semibold text-plum-950 transition-colors hover:bg-gold-400 disabled:cursor-wait disabled:opacity-60"
            >
              {running ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}
              {running ? "Building and validating…" : `Generate ${activeWf.badge}`}
            </button>
          </div>
        </form>

        {/* Output shelf */}
        <div className="card rounded-2xl p-6 lg:col-span-4">
          <div className="flex items-center justify-between border-b border-line pb-4">
            <div>
              <h2 className="font-display text-xl font-semibold text-ink">Your documents</h2>
              <p className="mt-1 text-sm text-muted">Validated and ready to download</p>
            </div>
            <span className="min-w-8 rounded-full bg-plum-900 px-2.5 py-1 text-center font-mono text-xs font-medium text-white tabular-nums">
              {jobs.length}
            </span>
          </div>

          <div className="mt-4 space-y-3">
            {jobs.length === 0 ? (
              <div className="flex flex-col items-center justify-center rounded-xl border-2 border-dashed border-line-strong bg-plum-50/50 px-6 py-12 text-center">
                <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-xl bg-white text-plum-600 ring-1 ring-line">
                  <Presentation className="h-6 w-6" />
                </div>
                <div className="font-display text-base font-semibold text-ink">Nothing generated yet</div>
                <p className="mt-1 max-w-xs text-sm leading-relaxed text-muted">
                  Start from a sample brief or upload a template, then generate your first deck or
                  Word report.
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
                    className="rounded-xl border border-line bg-white p-4 transition-colors hover:border-plum-600"
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex min-w-0 items-start gap-3">
                        <div
                          className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg ${
                            isPptx ? "bg-coral-100 text-coral-700" : "bg-moss-100 text-moss-700"
                          }`}
                        >
                          {isPptx ? <Presentation className="h-5 w-5" /> : <FileText className="h-5 w-5" />}
                        </div>
                        <div className="min-w-0">
                          <div className="truncate text-sm font-semibold text-ink">{job.filename}</div>
                          <div className="mt-0.5 line-clamp-2 text-xs text-muted">{job.prompt}</div>
                        </div>
                      </div>

                      <a
                        href={workspaceApi.downloadUrl(job.id)}
                        className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-plum-900 px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-plum-700"
                      >
                        <Download className="h-3.5 w-3.5" />
                        Download
                      </a>
                    </div>

                    <div className="mt-3 flex flex-wrap gap-1.5 border-t border-line pt-3 text-xs">
                      <span className="inline-flex items-center gap-1 rounded-full bg-moss-100 px-2.5 py-0.5 font-medium text-moss-700">
                        <CheckCircle2 className="h-3 w-3" />
                        {job.file_type.toUpperCase()} validated
                      </span>
                      {checks?.brand_gate?.status === "passed" && (
                        <span className="rounded-full bg-gold-100 px-2.5 py-0.5 font-medium text-gold-600">
                          Brand check passed
                        </span>
                      )}
                      {typeof checks?.opc_repair?.slides_kept === "number" && (
                        <span className="rounded-full bg-plum-50 px-2.5 py-0.5 font-mono text-[11px] font-medium text-plum-700">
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
