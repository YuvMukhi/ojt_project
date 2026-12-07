"use client";

import {
  CheckCircle2,
  Download,
  FilePlus2,
  FileText,
  Layers,
  Loader2,
  Pencil,
  Presentation,
  Upload,
} from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { type StudioJob, workspaceApi } from "@/lib/api";

const WORKFLOWS = [
  {
    id: "create_pptx",
    label: "Create Branded Deck (PPTX)",
    desc: "Generate a 16:9 corporate presentation with layout variety, OPC repair, and brand compliance validation.",
    icon: Presentation,
    primaryLabel: "Optional source document (.md, .txt, .docx, .csv)",
    primaryAccept: ".md,.txt,.docx,.csv",
    needsPrimary: false,
    needsExtras: false,
  },
  {
    id: "impersonate_pptx",
    label: "Template Impersonator (PPTX)",
    desc: "Upload a .pptx template and populate its design with your content or source documents.",
    icon: Layers,
    primaryLabel: "Template Presentation (.pptx) *",
    primaryAccept: ".pptx",
    needsPrimary: true,
    needsExtras: true,
    extraLabel: "Optional source content (.md, .txt, .docx, .csv)",
    extraAccept: ".md,.txt,.docx,.csv",
  },
  {
    id: "edit_pptx",
    label: "Edit Existing Deck (PPTX)",
    desc: "Update specific slides or append new slides to an existing PowerPoint file.",
    icon: Pencil,
    primaryLabel: "Existing Deck to Edit (.pptx) *",
    primaryAccept: ".pptx",
    needsPrimary: true,
    needsExtras: false,
  },
  {
    id: "append_pptx",
    label: "Append / Merge Decks (PPTX)",
    desc: "Combine a base deck with one or more part decks without modifying source files.",
    icon: FilePlus2,
    primaryLabel: "Base Deck (.pptx) *",
    primaryAccept: ".pptx",
    needsPrimary: true,
    needsExtras: true,
    extraLabel: "Part Decks to Append (.pptx, select 1 or more) *",
    extraAccept: ".pptx",
  },
  {
    id: "create_docx",
    label: "Executive Report (DOCX)",
    desc: "Generate a structured Word document with Table of Contents, headings, and key findings.",
    icon: FileText,
    primaryLabel: "Optional source document (.md, .txt, .docx, .csv)",
    primaryAccept: ".md,.txt,.docx,.csv",
    needsPrimary: false,
    needsExtras: false,
  },
];

export function StudioWorkspace({ initialBrief }: { initialBrief: string }) {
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
      {/* Left: Workflow Configuration */}
      <div className="space-y-5 lg:col-span-7">
        <div className="rounded-lg border border-[var(--border)] bg-white p-5">
          <h2 className="text-sm font-semibold text-[var(--text)]">1. Select Document Workflow</h2>
          <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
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
                  className={`flex items-start gap-2.5 rounded-md border p-3 text-left transition-colors cursor-pointer ${
                    selected
                      ? "border-[var(--accent)] bg-[var(--accent-soft)]/60"
                      : "border-[var(--border)] bg-white hover:bg-[var(--surface-subtle)]"
                  }`}
                >
                  <Icon
                    className={`mt-0.5 h-4 w-4 shrink-0 ${
                      selected ? "text-[var(--accent)]" : "text-[var(--text-muted)]"
                    }`}
                  />
                  <div>
                    <div className="text-xs font-semibold text-[var(--text)]">{wf.label}</div>
                    <div className="mt-0.5 text-[11px] leading-snug text-[var(--text-muted)]">
                      {wf.desc}
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        <form onSubmit={handleRun} className="space-y-4 rounded-lg border border-[var(--border)] bg-white p-5">
          <h2 className="text-sm font-semibold text-[var(--text)]">2. Inputs & Instructions</h2>

          <div>
            <label className="mb-1 block text-xs font-medium text-[var(--text-muted)]">
              {activeWf.primaryLabel}
            </label>
            <input
              type="file"
              accept={activeWf.primaryAccept}
              onChange={(e) => setPrimaryFile(e.target.files?.[0] ?? null)}
              className="block w-full rounded-md border border-[var(--border)] bg-[var(--surface-subtle)] p-2 text-xs"
            />
          </div>

          {activeWf.needsExtras && (
            <div>
              <label className="mb-1 block text-xs font-medium text-[var(--text-muted)]">
                {activeWf.extraLabel}
              </label>
              <input
                type="file"
                accept={activeWf.extraAccept}
                multiple
                onChange={(e) => setExtraFiles(Array.from(e.target.files ?? []))}
                className="block w-full rounded-md border border-[var(--border)] bg-[var(--surface-subtle)] p-2 text-xs"
              />
            </div>
          )}

          {workflow !== "append_pptx" && (
            <div>
              <label className="mb-1 block text-xs font-medium text-[var(--text-muted)]">
                {workflow === "edit_pptx"
                  ? "Edit Instructions (e.g., Update Slide 2 title to Q4 Results; add a slide on 2026 Outlook)"
                  : "Content Brief or Markdown Outline"}
              </label>
              <textarea
                rows={6}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="Enter bullet points, Markdown sections, or paste analysis findings from the Data Analysis tab..."
                className="w-full rounded-md border border-[var(--border)] bg-white p-3 text-sm text-[var(--text)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent)] focus:outline-none"
              />
            </div>
          )}

          <button
            type="submit"
            disabled={running}
            className="inline-flex items-center gap-2 rounded-md bg-[var(--accent)] px-4 py-2 text-sm font-medium text-white hover:bg-[var(--accent-hover)] disabled:opacity-50 cursor-pointer"
          >
            {running ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
            {running ? "Building & Validating..." : `Run ${activeWf.label}`}
          </button>
        </form>
      </div>

      {/* Right: Output History & Quality Gates */}
      <div className="space-y-3 lg:col-span-5">
        <div className="rounded-lg border border-[var(--border)] bg-white p-5">
          <h2 className="text-sm font-semibold text-[var(--text)]">Generated Documents</h2>
          <p className="mt-0.5 text-xs text-[var(--text-muted)]">
            Every PowerPoint deck runs through OPC XML repair and brand/layout quality checks.
          </p>

          <div className="mt-4 space-y-3">
            {jobs.length === 0 ? (
              <div className="rounded-md border border-dashed border-[var(--border)] p-6 text-center text-xs text-[var(--text-muted)]">
                No documents generated yet. Configure a workflow on the left to build your first deck or report.
              </div>
            ) : (
              jobs.map((job) => (
                <div
                  key={job.id}
                  className="space-y-2.5 rounded-md border border-[var(--border)] bg-[var(--surface-subtle)] p-3.5"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="truncate text-xs font-semibold text-[var(--text)]">
                        {job.filename}
                      </div>
                      <div className="mt-0.5 truncate text-[11px] text-[var(--text-muted)]">
                        {job.prompt}
                      </div>
                    </div>
                    <a
                      href={workspaceApi.downloadUrl(job.id)}
                      className="inline-flex shrink-0 items-center gap-1 rounded bg-[var(--accent)] px-2.5 py-1 text-xs font-medium text-white hover:bg-[var(--accent-hover)]"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Download
                    </a>
                  </div>

                  <div className="flex flex-wrap gap-1.5 text-[11px]">
                    <span className="inline-flex items-center gap-1 rounded bg-[var(--success-soft)] px-2 py-0.5 font-medium text-[var(--success)]">
                      <CheckCircle2 className="h-3 w-3" />
                      {job.file_type.toUpperCase()} Ready
                    </span>
                    {Boolean((job.checks as Record<string, { status?: string }>)?.brand_gate?.status === "passed") && (
                      <span className="rounded bg-[var(--success-soft)] px-2 py-0.5 font-medium text-[var(--success)]">
                        Brand Gate Passed
                      </span>
                    )}
                    {typeof (job.checks as Record<string, { slides_kept?: number }>)?.opc_repair?.slides_kept === "number" && (
                      <span className="rounded border border-[var(--border)] bg-white px-2 py-0.5 text-[var(--text-muted)]">
                        {(job.checks as Record<string, { slides_kept: number }>).opc_repair.slides_kept} slides verified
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
