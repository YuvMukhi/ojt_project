"use client";

import { motion } from "framer-motion";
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
    <div className="min-h-screen">
      {/* Frosted Editorial Top Bar */}
      <header className="sticky top-0 z-30 h-16 border-b border-slate-200/80 bg-white/85 backdrop-blur-xl">
        <div className="mx-auto flex h-full max-w-[1600px] items-center justify-between px-5 sm:px-6">
          {/* Brand Mark */}
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-900 text-white shadow-sm">
              <BarChart3 className="h-4.5 w-4.5" />
            </div>
            <div className="leading-tight">
              <div className="font-display text-[15px] font-bold text-slate-900">
                Analytica Studio
              </div>
              <div className="text-[11px] font-medium text-slate-500">
                Data Intelligence & Document Automation
              </div>
            </div>
          </div>

          {/* Centered Animated Segmented Switcher */}
          <nav className="relative flex items-center gap-1 rounded-full border border-slate-200/90 bg-slate-100/80 p-1">
            {[
              { id: "data" as const, label: "Data Analysis", icon: FileSpreadsheet, activeDot: "bg-sky-600" },
              { id: "studio" as const, label: "Document Studio", icon: Presentation, activeDot: "bg-emerald-600" },
            ].map((item) => {
              const active = tab === item.id;
              const Icon = item.icon;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setTab(item.id)}
                  className={`relative z-10 inline-flex items-center gap-2 rounded-full px-4 py-1.5 text-xs font-semibold transition-colors cursor-pointer ${
                    active ? "text-slate-900" : "text-slate-500 hover:text-slate-800"
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="activeWorkspacePill"
                      transition={{ type: "spring", stiffness: 420, damping: 32 }}
                      className="absolute inset-0 -z-10 rounded-full bg-white shadow-sm ring-1 ring-slate-900/5"
                    />
                  )}
                  <span
                    className={`h-1.5 w-1.5 rounded-full transition-colors ${
                      active ? item.activeDot : "bg-slate-300"
                    }`}
                  />
                  <Icon className="h-3.5 w-3.5" />
                  {item.label}
                </button>
              );
            })}
          </nav>

          {/* Engine Health Pill */}
          <div className="hidden items-center gap-2 sm:flex">
            <span
              className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-[11px] font-semibold ${
                apiOnline === true
                  ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                  : apiOnline === false
                  ? "border-rose-200 bg-rose-50 text-rose-700"
                  : "border-slate-200 bg-slate-50 text-slate-500"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  apiOnline === true
                    ? "bg-emerald-500 shadow-[0_0_0_3px_rgba(16,185,129,0.2)]"
                    : apiOnline === false
                    ? "bg-rose-500"
                    : "bg-slate-400"
                }`}
              />
              {apiOnline === true ? "Engine Ready" : apiOnline === false ? "Backend Offline" : "Connecting"}
            </span>
          </div>
        </div>
      </header>

      {/* Keep both workspaces mounted for instant 0ms switching and preserved state */}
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
