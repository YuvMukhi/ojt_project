"use client";

import { BarChart3, FileSpreadsheet, Presentation } from "lucide-react";
import { useEffect, useState } from "react";

import { DataWorkspace } from "@/components/data-workspace";
import { StudioWorkspace } from "@/components/studio-workspace";
import { workspaceApi } from "@/lib/api";

type ActiveTab = "data" | "studio";

export default function UnifiedWorkspacePage() {
  const [tab, setTab] = useState<ActiveTab>("data");
  const [studioBrief, setStudioBrief] = useState("");
  const [apiOnline, setApiOnline] = useState<boolean | null>(null);

  useEffect(() => {
    workspaceApi
      .health()
      .then(() => setApiOnline(true))
      .catch(() => setApiOnline(false));
  }, []);

  function handleSendToStudio(brief: string) {
    setStudioBrief(brief);
    setTab("studio");
  }

  return (
    <div className="min-h-screen bg-[var(--bg)]">
      {/* Clean Enterprise Top Navigation Bar */}
      <header className="sticky top-0 z-20 flex h-14 items-center justify-between border-b border-[var(--border)] bg-white px-5">
        <div className="flex items-center gap-6">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-md bg-[var(--accent)] text-white">
              <BarChart3 className="h-4 w-4" />
            </div>
            <div className="leading-tight">
              <div className="text-sm font-semibold tracking-tight text-[var(--text)]">
                Analytics & Document Workspace
              </div>
            </div>
          </div>

          <nav className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setTab("data")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer ${
                tab === "data"
                  ? "bg-[var(--accent-soft)] text-[var(--accent)]"
                  : "text-[var(--text-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--text)]"
              }`}
            >
              <FileSpreadsheet className="h-3.5 w-3.5" />
              Data Analysis
            </button>
            <button
              type="button"
              onClick={() => setTab("studio")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer ${
                tab === "studio"
                  ? "bg-[var(--accent-soft)] text-[var(--accent)]"
                  : "text-[var(--text-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--text)]"
              }`}
            >
              <Presentation className="h-3.5 w-3.5" />
              Document Studio
            </button>
          </nav>
        </div>

        <div className="flex items-center gap-2 text-xs">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-medium ${
              apiOnline === true
                ? "border-emerald-200 bg-[var(--success-soft)] text-[var(--success)]"
                : apiOnline === false
                ? "border-red-200 bg-red-50 text-red-700"
                : "border-[var(--border)] bg-[var(--surface-subtle)] text-[var(--text-muted)]"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                apiOnline === true
                  ? "bg-emerald-600"
                  : apiOnline === false
                  ? "bg-red-600"
                  : "bg-gray-400"
              }`}
            />
            {apiOnline === true ? "API Online" : apiOnline === false ? "API Offline" : "Connecting..."}
          </span>
        </div>
      </header>

      {/* Keep both workspaces mounted for instant 0ms tab switching and preserved state */}
      <main>
        <div className={tab === "data" ? "block" : "hidden"}>
          <DataWorkspace onSendToStudio={handleSendToStudio} />
        </div>
        <div className={tab === "studio" ? "block" : "hidden"}>
          <StudioWorkspace initialBrief={studioBrief} />
        </div>
      </main>
    </div>
  );
}
