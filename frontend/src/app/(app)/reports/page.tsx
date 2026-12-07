"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Download, FileText, Loader2, Sparkles } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Badge, Button, Card, Skeleton, Textarea } from "@/components/ui/primitives";
import { api } from "@/lib/api-client";

export default function ReportsPage() {
  const qc = useQueryClient();
  const [templateId, setTemplateId] = useState("");
  const [requestText, setRequestText] = useState("");
  const [selectedFileIds, setSelectedFileIds] = useState<string[]>([]);

  const { data: templates } = useQuery({
    queryKey: ["templates"],
    queryFn: api.listTemplates,
  });

  const { data: files } = useQuery({
    queryKey: ["files"],
    queryFn: api.listFiles,
  });

  const { data: reports, isLoading } = useQuery({
    queryKey: ["reports"],
    queryFn: api.listReports,
    refetchInterval: (query) => {
      const items = query.state.data;
      const hasActive = items?.some((r) => r.status === "queued" || r.status === "running");
      return hasActive ? 2000 : false;
    },
  });

  const createMut = useMutation({
    mutationFn: api.createReport,
    onSuccess: () => {
      toast.success("Report generation job queued");
      setRequestText("");
      qc.invalidateQueries({ queryKey: ["reports"] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  async function handleDownload(jobId: string) {
    try {
      const blob = await api.downloadReportBlob(jobId);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `insightforge-report-${jobId.slice(0, 8)}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Download failed");
    }
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Branded Report Generator</h1>
        <p className="text-sm text-[var(--text-muted)]">
          Generate PPTX decks or DOCX briefs from templates with governed queries, charts, lineage,
          and automated QA checks.
        </p>
      </div>

      {/* Create Report Form */}
      <Card className="space-y-4 p-6">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div>
            <label className="mb-1.5 block text-xs font-medium">Select Template</label>
            <select
              value={templateId}
              onChange={(e) => setTemplateId(e.target.value)}
              className="h-10 w-full rounded-xl border border-[var(--border)] bg-[var(--surface)] px-3 text-sm"
            >
              <option value="">Choose a PPTX or DOCX template...</option>
              {templates?.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} ({t.file_type.toUpperCase()})
                </option>
              ))}
            </select>
          </div>

          {files && files.length > 0 && (
            <div>
              <label className="mb-1.5 block text-xs font-medium">
                Optional: Include Uploaded Files
              </label>
              <div className="flex flex-wrap gap-1.5 pt-1">
                {files.map((f) => {
                  const active = selectedFileIds.includes(f.id);
                  return (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() =>
                        setSelectedFileIds((prev) =>
                          prev.includes(f.id) ? prev.filter((x) => x !== f.id) : [...prev, f.id]
                        )
                      }
                      className={`rounded-full border px-2.5 py-1 text-xs cursor-pointer ${
                        active
                          ? "border-[var(--accent)] bg-[var(--accent-soft)] text-[var(--accent)]"
                          : "border-[var(--border)] text-[var(--text-muted)]"
                      }`}
                    >
                      {f.original_name}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        <div>
          <label className="mb-1.5 block text-xs font-medium">Describe Your Report</label>
          <Textarea
            rows={3}
            placeholder="e.g., Executive HR & Finance review: attrition rate by department; 2026 budget utilization by department"
            value={requestText}
            onChange={(e) => setRequestText(e.target.value)}
          />
        </div>

        <Button
          disabled={!templateId || requestText.trim().length < 3 || createMut.isPending}
          onClick={() =>
            createMut.mutate({
              template_id: templateId,
              request: requestText.trim(),
              file_ids: selectedFileIds.length ? selectedFileIds : undefined,
            })
          }
        >
          <Sparkles className="h-4 w-4" />
          {createMut.isPending ? "Starting job..." : "Generate Report"}
        </Button>
      </Card>

      {/* Jobs list */}
      <div className="space-y-3">
        <h2 className="text-sm font-semibold text-[var(--text-muted)]">Recent Report Jobs</h2>
        {isLoading ? (
          <Skeleton className="h-32 w-full" />
        ) : reports && reports.length > 0 ? (
          reports.map((job) => (
            <Card key={job.id} className="space-y-3 p-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <FileText className="h-5 w-5 text-[var(--accent)]" />
                  <div>
                    <div className="text-sm font-medium">{job.request_text}</div>
                    <div className="text-xs text-[var(--text-muted)]">
                      Job {job.id.slice(0, 8)} • {new Date(job.created_at).toLocaleString()}
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <Badge
                    variant={
                      job.status === "done"
                        ? "success"
                        : job.status === "failed"
                        ? "danger"
                        : "accent"
                    }
                  >
                    {(job.status === "queued" || job.status === "running") && (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    )}
                    {job.status} ({job.progress}%)
                  </Badge>
                  {job.status === "done" && (
                    <Button size="sm" onClick={() => handleDownload(job.id)}>
                      <Download className="h-3.5 w-3.5" />
                      Download
                    </Button>
                  )}
                </div>
              </div>

              {(job.status === "queued" || job.status === "running") && (
                <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--surface-muted)]">
                  <div
                    className="h-full bg-[var(--accent)] transition-all duration-300"
                    style={{ width: `${job.progress}%` }}
                  />
                </div>
              )}

              {job.error && (
                <div className="rounded-lg bg-rose-500/10 p-3 text-xs text-rose-600 dark:text-rose-400">
                  {job.error}
                </div>
              )}

              {job.lineage_json && (
                <div className="space-y-2 rounded-xl bg-[var(--surface-muted)]/60 p-3.5 text-xs">
                  <div className="flex items-center gap-2 font-medium">
                    {job.lineage_json.qa_passed ? (
                      <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                    ) : (
                      <AlertTriangle className="h-4 w-4 text-amber-500" />
                    )}
                    Lineage: {job.lineage_json.queries?.length ?? 0} verified query step(s)
                  </div>
                  {job.warnings_json && job.warnings_json.length > 0 && (
                    <ul className="list-disc space-y-1 pl-5 text-amber-700 dark:text-amber-400">
                      {job.warnings_json.map((w, i) => (
                        <li key={i}>{w}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </Card>
          ))
        ) : (
          <Card className="p-8 text-center text-sm text-[var(--text-muted)]">
            No report jobs yet. Pick a template above to generate your first deck or brief.
          </Card>
        )}
      </div>
    </div>
  );
}
