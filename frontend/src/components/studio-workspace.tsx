"use client";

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
    desc: "Generate a 16:9 corporate presentation with layout variety, OPC repair, and brand compliance gate.",
    icon: Presentation,
    accentBg: "bg-emerald-50",
    accentBorder: "border-emerald-500",
    accentIcon: "text-emerald-600",
    badgeClass: "bg-emerald-100 text-emerald-800",
    buttonClass: "bg-emerald-600 hover:bg-emerald-700",
    primaryLabel: "Optional source document (.md, .txt, .docx, .csv)",
    primaryAccept: ".md,.txt,.docx,.csv",
    needsPrimary: false,
    needsExtras: false,
  },
  {
    id: "impersonate_pptx",
    label: "Template Impersonator",
    badge: "PPTX",
    desc: "Match an uploaded .pptx template's theme and layouts, populated from your brief or source files.",
    icon: Layers,
    accentBg: "bg-amber-50",
    accentBorder: "border-amber-500",
    accentIcon: "text-amber-600",
    badgeClass: "bg-amber-100 text-amber-800",
    buttonClass: "bg-amber-600 hover:bg-amber-700",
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
    desc: "Update specific slide numbers or add new slides to an existing PowerPoint presentation.",
    icon: Pencil,
    accentBg: "bg-teal-50",
    accentBorder: "border-teal-500",
    accentIcon: "text-teal-600",
    badgeClass: "bg-teal-100 text-teal-800",
    buttonClass: "bg-teal-600 hover:bg-teal-700",
    primaryLabel: "Existing Deck to Edit (.pptx) *",
    primaryAccept: ".pptx",
    needsPrimary: true,
    needsExtras: false,
  },
  {
    id: "append_pptx",
    label: "Append / Merge Decks",
    badge: "PPTX",
    desc: "Combine a base deck with one or more part decks cleanly without modifying any input files.",
    icon: FilePlus2,
    accentBg: "bg-orange-50",
    accentBorder: "border-orange-500",
    accentIcon: "text-orange-600",
    badgeClass: "bg-orange-100 text-orange-800",
    buttonClass: "bg-orange-600 hover:bg-orange-700",
    primaryLabel: "Base Deck (.pptx) *",
    primaryAccept: ".pptx",
    needsPrimary: true,
    needsExtras: true,
    extraLabel: "Part Decks to Append (.pptx, select 1 or more) *",
    extraAccept: ".pptx",
  },
  {
    id: "create_docx",
    label: "Executive Report",
    badge: "DOCX",
    desc: "Generate a structured Word document with Table of Contents, styled sections, and findings.",
    icon: FileText,
    accentBg: "bg-sky-50",
    accentBorder: "border-sky-500",
    accentIcon: "text-sky-600",
    badgeClass: "bg-sky-100 text-sky-800",
    buttonClass: "bg-sky-600 hover:bg-sky-700",
    primaryLabel: "Optional source document (.md, .txt, .docx, .csv)",
    primaryAccept: ".md,.txt,.docx,.csv",
    needsPrimary: false,
    needsExtras: false,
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
    <div className="mx-auto grid max-w-6xl grid-cols-1 gap-6 p-6 lg:grid-cols-12">
      {/* Left: Workflow Picker & Form */}
      <div className="space-y-5 lg:col-span-7">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900">1. Choose Document Workflow</h2>
            <span className="text-xs text-slate-500">5 automated Office pipelines</span>
          </div>

          <div className="mt-3.5 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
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
                  className={`flex items-start gap-3 rounded-lg border-2 p-3.5 text-left transition-all cursor-pointer ${
                    selected
                      ? `${wf.accentBorder} ${wf.accentBg} shadow-2xs`
                      : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50"
                  }`}
                >
                  <div
                    className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${
                      selected ? "bg-white shadow-2xs" : "bg-slate-100"
                    }`}
                  >
                    <Icon className={`h-4 w-4 ${wf.accentIcon}`} />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-slate-900">{wf.label}</span>
                      <span className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${wf.badgeClass}`}>
                        {wf.badge}
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] leading-snug text-slate-600">{wf.desc}</p>
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        {/* Inputs Card */}
        <form
          onSubmit={handleRun}
          className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-xs"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900">2. Provide Files & Content</h2>
            <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${activeWf.badgeClass}`}>
              {activeWf.label}
            </span>
          </div>

          {/* Primary File Dropzone */}
          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-700">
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
              <div className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50/70 px-3.5 py-2.5 text-xs">
                <div className="flex items-center gap-2 font-medium text-emerald-900">
                  <FileCheck2 className="h-4 w-4 text-emerald-600" />
                  <span className="truncate">{primaryFile.name}</span>
                  <span className="text-emerald-700">
                    ({(primaryFile.size / 1024).toFixed(1)} KB)
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setPrimaryFile(null);
                    if (primaryRef.current) primaryRef.current.value = "";
                  }}
                  className="rounded p-1 text-emerald-700 hover:bg-emerald-100 cursor-pointer"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => primaryRef.current?.click()}
                className="flex w-full items-center justify-center gap-2 rounded-lg border-2 border-dashed border-slate-200 bg-slate-50/70 px-4 py-3.5 text-xs font-medium text-slate-600 transition-colors hover:border-slate-400 hover:bg-slate-100/70 cursor-pointer"
              >
                <UploadCloud className="h-4 w-4 text-slate-500" />
                Click to choose file ({activeWf.primaryAccept})
              </button>
            )}
          </div>

          {/* Extra Files Dropzone */}
          {activeWf.needsExtras && (
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-700">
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
                className="flex w-full items-center justify-center gap-2 rounded-lg border-2 border-dashed border-slate-200 bg-slate-50/70 px-4 py-3 text-xs font-medium text-slate-600 hover:border-slate-400 hover:bg-slate-100/70 cursor-pointer"
              >
                <UploadCloud className="h-4 w-4 text-slate-500" />
                {extraFiles.length > 0
                  ? `${extraFiles.length} file(s) selected: ${extraFiles.map((f) => f.name).join(", ")}`
                  : `Click to choose file(s) (${activeWf.extraAccept})`}
              </button>
            </div>
          )}

          {workflow !== "append_pptx" && (
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-700">
                {workflow === "edit_pptx"
                  ? "Edit Instructions (e.g., Update Slide 2 title to Q4 Results; add a slide on 2026 Outlook)"
                  : "Content Brief, Bullet Points, or Markdown Sections"}
              </label>
              <textarea
                rows={6}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="Paste your executive brief, Markdown outline, or findings sent from Data Analysis..."
                className="w-full rounded-lg border border-slate-200 bg-slate-50/40 p-3.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-emerald-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-emerald-500/15"
              />
            </div>
          )}

          <button
            type="submit"
            disabled={running}
            className={`inline-flex items-center gap-2 rounded-lg px-5 py-2.5 text-sm font-semibold text-white shadow-xs transition-colors disabled:opacity-50 cursor-pointer ${activeWf.buttonClass}`}
          >
            {running ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <ShieldCheck className="h-4 w-4" />
            )}
            {running ? "Generating & Running Quality Gates..." : `Generate ${activeWf.badge}`}
          </button>
        </form>
      </div>

      {/* Right: Output History & Quality Gates */}
      <div className="lg:col-span-5">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900">Generated Outputs</h2>
            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-600">
              {jobs.length}
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-500">
            PowerPoint outputs are automatically verified by OPC XML Repair, Layout Variety, and
            Brand Compliance gates.
          </p>

          <div className="mt-4 space-y-3">
            {jobs.length === 0 ? (
              <div className="rounded-lg border-2 border-dashed border-slate-200 bg-slate-50/50 p-8 text-center">
                <Presentation className="mx-auto mb-2 h-8 w-8 text-slate-400" />
                <div className="text-xs font-semibold text-slate-700">No documents built yet</div>
                <p className="mt-1 text-[11px] text-slate-500">
                  Select a workflow on the left to create, impersonate, edit, or merge Office files.
                </p>
              </div>
            ) : (
              jobs.map((job) => (
                <div
                  key={job.id}
                  className="space-y-3 rounded-lg border border-slate-200 bg-slate-50/70 p-4 transition-colors hover:border-slate-300"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="truncate text-xs font-semibold text-slate-900">
                        {job.filename}
                      </div>
                      <div className="mt-0.5 line-clamp-2 text-[11px] text-slate-600">
                        {job.prompt}
                      </div>
                    </div>
                    <a
                      href={workspaceApi.downloadUrl(job.id)}
                      className="inline-flex shrink-0 items-center gap-1.5 rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white shadow-2xs hover:bg-slate-800"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Download
                    </a>
                  </div>

                  <div className="flex flex-wrap gap-1.5 text-[11px]">
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 font-semibold text-emerald-800">
                      <CheckCircle2 className="h-3 w-3" />
                      {job.file_type.toUpperCase()} Ready
                    </span>
                    {Boolean(
                      (job.checks as Record<string, { status?: string }>)?.brand_gate?.status ===
                        "passed"
                    ) && (
                      <span className="rounded-full bg-teal-100 px-2.5 py-0.5 font-semibold text-teal-800">
                        Brand Gate Passed
                      </span>
                    )}
                    {typeof (job.checks as Record<string, { slides_kept?: number }>)?.opc_repair
                      ?.slides_kept === "number" && (
                      <span className="rounded-full bg-sky-100 px-2.5 py-0.5 font-semibold text-sky-800">
                        {
                          (job.checks as Record<string, { slides_kept: number }>).opc_repair
                            .slides_kept
                        }{" "}
                        slides verified
                      </span>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
