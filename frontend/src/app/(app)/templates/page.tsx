"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LayoutTemplate, Lock, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { Badge, Button, Card, Input, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api-client";

export default function TemplatesPage() {
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [name, setName] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);

  const { data: me } = useQuery({ queryKey: ["me"], queryFn: api.getMe });
  const { data: templates, isLoading } = useQuery({
    queryKey: ["templates"],
    queryFn: api.listTemplates,
  });

  const canUpload =
    me?.access_profile.role === "manager" || me?.access_profile.role === "admin";

  const uploadMut = useMutation({
    mutationFn: ({ file, title }: { file: File; title?: string }) =>
      api.uploadTemplate(file, title),
    onSuccess: (res) => {
      toast.success(`Template "${res.name}" analyzed and saved`);
      setName("");
      setSelectedFile(null);
      if (fileRef.current) fileRef.current.value = "";
      qc.invalidateQueries({ queryKey: ["templates"] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Report Templates</h1>
        <p className="text-sm text-[var(--text-muted)]">
          Upload branded PPTX or DOCX templates with <code>{"{{placeholder}}"}</code> tags. Only
          Managers and Admins can upload new templates.
        </p>
      </div>

      {canUpload ? (
        <Card className="space-y-4 p-6">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1.5 block text-xs font-medium">Template Name</label>
              <Input
                placeholder="Quarterly Board Deck"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-medium">PPTX or DOCX File</label>
              <input
                ref={fileRef}
                type="file"
                accept=".pptx,.docx"
                onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
                className="block w-full rounded-xl border border-[var(--border)] bg-[var(--surface)] p-2 text-xs"
              />
            </div>
          </div>
          <Button
            disabled={!selectedFile || uploadMut.isPending}
            onClick={() =>
              selectedFile &&
              uploadMut.mutate({ file: selectedFile, title: name.trim() || undefined })
            }
          >
            <Upload className="h-4 w-4" />
            {uploadMut.isPending ? "Analyzing template..." : "Upload & Analyze Template"}
          </Button>
        </Card>
      ) : (
        <Card className="flex items-center gap-3 p-5 text-sm text-[var(--text-muted)]">
          <Lock className="h-5 w-5" />
          Uploading templates requires Manager or Admin access.
        </Card>
      )}

      {isLoading ? (
        <Skeleton className="h-32 w-full" />
      ) : templates && templates.length > 0 ? (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {templates.map((t) => (
            <Card key={t.id} className="space-y-3 p-5">
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[var(--accent-soft)] text-[var(--accent)]">
                    <LayoutTemplate className="h-5 w-5" />
                  </div>
                  <div>
                    <div className="text-sm font-semibold">{t.name}</div>
                    <div className="text-xs text-[var(--text-muted)]">
                      {t.analysis_json.slide_count
                        ? `${t.analysis_json.slide_count} slides`
                        : `${t.analysis_json.section_count ?? 0} sections`}
                    </div>
                  </div>
                </div>
                <Badge variant="accent" className="uppercase">
                  {t.file_type}
                </Badge>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {(t.analysis_json.placeholders ?? []).map((p, idx) => (
                  <Badge key={`${p.name}-${idx}`}>
                    {p.name} ({p.kind})
                  </Badge>
                ))}
              </div>
            </Card>
          ))}
        </div>
      ) : (
        <Card className="p-8 text-center text-sm text-[var(--text-muted)]">
          No templates available yet.
        </Card>
      )}
    </div>
  );
}
