"use client";

import { motion } from "framer-motion";
import { FileSpreadsheet, Presentation } from "lucide-react";
import { useEffect, useState } from "react";

import { DataWorkspace } from "@/components/data-workspace";
import { StudioWorkspace } from "@/components/studio-workspace";
import { workspaceApi } from "@/lib/api";

type ActiveTab = "data" | "studio";

const TABS = [
  { id: "data" as const, label: "Data Analysis", icon: FileSpreadsheet },
  { id: "studio" as const, label: "Document Studio", icon: Presentation },
];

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
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 h-16 bg-plum-950 text-white">
        <div className="mx-auto flex h-full max-w-[1600px] items-center justify-between gap-4 px-5 sm:px-6">
          {/* Wordmark */}
          <div className="flex items-center gap-3">
            <div
              aria-hidden
              className="relative flex h-9 w-9 items-end justify-center gap-[3px] rounded-lg bg-gold-500 pb-[9px]"
            >
              <span className="h-[9px] w-[5px] rounded-[1px] bg-plum-950" />
              <span className="h-[15px] w-[5px] rounded-[1px] bg-plum-950" />
              <span className="h-[21px] w-[5px] rounded-[1px] bg-plum-950" />
            </div>
            <div className="leading-tight">
              <div className="font-display text-[17px] font-bold">Analytica Studio</div>
              <div className="hidden text-xs text-plum-300 sm:block">
                From spreadsheets to finished documents
              </div>
            </div>
          </div>

          {/* Workspace switcher */}
          <nav aria-label="Workspace" className="flex h-full items-stretch gap-1">
            {TABS.map((item) => {
              const active = tab === item.id;
              const Icon = item.icon;
              return (
                <button
                  key={item.id}
                  type="button"
                  aria-current={active ? "page" : undefined}
                  onClick={() => setTab(item.id)}
                  className={`relative inline-flex cursor-pointer items-center gap-2 px-3 text-sm font-medium transition-colors sm:px-4 ${
                    active ? "text-white" : "text-plum-300 hover:text-white"
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  <span className="max-sm:sr-only">{item.label}</span>
                  {active && (
                    <motion.span
                      layoutId="activeWorkspaceTab"
                      transition={{ type: "spring", stiffness: 420, damping: 34 }}
                      className="absolute inset-x-2 bottom-0 h-[3px] rounded-t-full bg-gold-500"
                    />
                  )}
                </button>
              );
            })}
          </nav>

          {/* Engine status */}
          <div
            role="status"
            className="hidden items-center gap-2 text-xs font-medium text-plum-200 sm:flex"
          >
            <span
              className={`h-2 w-2 rounded-full ${
                apiOnline === true
                  ? "bg-emerald-400 shadow-[0_0_0_3px_rgba(52,211,153,0.2)]"
                  : apiOnline === false
                  ? "bg-coral-600 shadow-[0_0_0_3px_rgba(212,72,43,0.3)]"
                  : "animate-pulse bg-plum-300"
              }`}
            />
            {apiOnline === true ? "Engine ready" : apiOnline === false ? "Backend offline" : "Connecting"}
          </div>
        </div>
      </header>

      {/* Both workspaces stay mounted so switching is instant and state is preserved */}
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
