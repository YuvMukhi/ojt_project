"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileSpreadsheet, Trash2, UploadCloud } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { Badge, Button, Card, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api-client";
import { formatBytes } from "@/lib/utils";

export default function FilesPage() {
  const qc = useQueryClient();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);

  const { data: files, isLoading } = useQuery({
    queryKey: ["files"],
    queryFn: api.listFiles,
  });

  const uploadMut = useMutation({
    mutationFn: api.uploadFile,
    onSuccess: (res) => {
      toast.success(`Uploaded ${res.original_name} (${res.profile_json.row_count} rows)`);
      qc.invalidateQueries({ queryKey: ["files"] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const deleteMut = useMutation({
    mutationFn: api.deleteFile,
    onSuccess: () => {
      toast.success("File deleted");
      qc.invalidateQueries({ queryKey: ["files"] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  function handleFileList(list: FileList | null) {
    if (!list) return;
    Array.from(list).forEach((f) => uploadMut.mutate(f));
  }

  const count = files?.length ?? 0;

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Uploaded Files</h1>
          <p className="text-sm text-[var(--text-muted)]">
            Upload up to 5 CSV or Excel (.xlsx) files for isolated DuckDB ad-hoc analysis and joins.
          </p>
        </div>
        <Badge variant="accent">{count} / 5 files used</Badge>
      </div>

      {/* Drag and drop zone */}
      <Card
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          handleFileList(e.dataTransfer.files);
        }}
        className={`flex flex-col items-center justify-center border-2 border-dashed p-10 text-center transition-colors ${
          dragging ? "border-[var(--accent)] bg-[var(--accent-soft)]/50" : "border-[var(--border)]"
        }`}
      >
        <UploadCloud className="mb-3 h-10 w-10 text-[var(--accent)]" />
        <p className="text-sm font-medium">Drag and drop CSV or Excel files here</p>
        <p className="mt-1 text-xs text-[var(--text-muted)]">
          Max 5 files per user, up to 10 MB each. Files are sandboxed to your account only.
        </p>
        <input
          ref={inputRef}
          type="file"
          accept=".csv,.xlsx"
          multiple
          className="hidden"
          onChange={(e) => handleFileList(e.target.files)}
        />
        <Button
          variant="outline"
          size="sm"
          className="mt-4"
          disabled={uploadMut.isPending || count >= 5}
          onClick={() => inputRef.current?.click()}
        >
          {uploadMut.isPending ? "Profiling file..." : "Choose files"}
        </Button>
      </Card>

      {/* Uploaded file cards */}
      {isLoading ? (
        <div className="space-y-3">
          <Skeleton className="h-32 w-full" />
          <Skeleton className="h-32 w-full" />
        </div>
      ) : files && files.length > 0 ? (
        <div className="space-y-4">
          {files.map((f) => (
            <Card key={f.id} className="p-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[var(--accent-soft)] text-[var(--accent)]">
                    <FileSpreadsheet className="h-5 w-5" />
                  </div>
                  <div>
                    <div className="text-sm font-semibold">{f.original_name}</div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-[var(--text-muted)]">
                      <span>{formatBytes(f.size_bytes)}</span>
                      <span>•</span>
                      <span>{f.profile_json.row_count} rows</span>
                      <span>•</span>
                      <span>{f.profile_json.column_count} columns</span>
                      <span>•</span>
                      <code className="rounded bg-[var(--surface-muted)] px-1.5 py-0.5 text-[11px]">
                        {f.table_name}
                      </code>
                    </div>
                  </div>
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => deleteMut.mutate(f.id)}
                  disabled={deleteMut.isPending}
                >
                  <Trash2 className="h-4 w-4 text-rose-500" />
                  Delete
                </Button>
              </div>

              <div className="mt-4 flex flex-wrap gap-2">
                {f.profile_json.columns.map((col) => (
                  <div
                    key={col.name}
                    className="rounded-lg border border-[var(--border)] bg-[var(--surface-muted)]/50 px-2.5 py-1.5 text-xs"
                  >
                    <span className="font-medium">{col.name}</span>{" "}
                    <span className="text-[var(--text-muted)]">({col.dtype})</span>
                    {col.null_count > 0 && (
                      <span className="ml-1 text-[11px] text-amber-600">
                        {col.null_count} nulls
                      </span>
                    )}
                  </div>
                ))}
              </div>
            </Card>
          ))}
        </div>
      ) : (
        <Card className="p-8 text-center text-sm text-[var(--text-muted)]">
          No files uploaded yet. Upload a CSV or Excel workbook to start analyzing it in Chat.
        </Card>
      )}
    </div>
  );
}
