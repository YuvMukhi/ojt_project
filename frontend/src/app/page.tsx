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
    <div className="min-h-screen bg-[var(--canvas)]">
      {/* Dark Slate Top Navigation Bar for crisp contrast & multi-tone hierarchy */}
      <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b border-[var(--nav-border)] bg-[var(--nav-bg)] px-5 text-white shadow-sm">
        <div className="flex items-center gap-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-sky-500 text-white shadow-sm">
              <BarChart3 className="h-5 w-5" />
            </div>
            <div className="leading-tight">
              <div className="text-sm font-semibold tracking-tight text-white">
                Analytics & Document Workspace
              </div>
              <div className="text-[11px] text-slate-400">
                Data Query Engine & Office Deck Studio
              </div>
            </div>
          </div>

          <nav className="flex items-center gap-1.5 rounded-lg bg-slate-800/80 p-1">
            <button
              type="button"
              onClick={() => setTab("data")}
              className={`inline-flex items-center gap-2 rounded-md px-3.5 py-1.5 text-xs font-semibold transition-all cursor-pointer ${
                tab === "data"
                  ? "bg-sky-500 text-white shadow-sm"
                  : "text-slate-300 hover:bg-slate-700/70 hover:text-white"
              }`}
            >
              <FileSpreadsheet className="h-3.5 w-3.5" />
              Data Analysis
            </button>
            <button
              type="button"
              onClick={() => setTab("studio")}
              className={`inline-flex items-center gap-2 rounded-md px-3.5 py-1.5 text-xs font-semibold transition-all cursor-pointer ${
                tab === "studio"
                  ? "bg-emerald-500 text-white shadow-sm"
                  : "text-slate-300 hover:bg-slate-700/70 hover:text-white"
              }`}
            >
              <Presentation className="h-3.5 w-3.5" />
              Document Studio
            </button>
          </nav>
        </div>

        <div className="flex items-center gap-2 text-xs">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[11px] font-medium ${
              apiOnline === true
                ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30"
                : apiOnline === false
                ? "bg-rose-500/15 text-rose-300 ring-1 ring-rose-500/30"
                : "bg-slate-700/60 text-slate-300"
            }`}
          >
            <span
              className={`h-2 w-2 rounded-full ${
                apiOnline === true
                  ? "bg-emerald-400"
                  : apiOnline === false
                  ? "bg-rose-400"
                  : "bg-slate-400"
              }`}
            />
            {apiOnline === true ? "Engine Connected" : apiOnline === false ? "Engine Offline" : "Checking..."}
          </span>
        </div>
      </header>

      {/* Both workspaces remain mounted for instant 0ms switching */}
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
