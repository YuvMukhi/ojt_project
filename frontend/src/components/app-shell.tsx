"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  FileSpreadsheet,
  FileText,
  LayoutTemplate,
  Menu,
  MessageSquare,
  Moon,
  Settings,
  Shield,
  Sparkles,
  Sun,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";
import { useState } from "react";
import { toast } from "sonner";

import { Badge, Button } from "@/components/ui/primitives";
import { api, getActivePersona, setActivePersona } from "@/lib/api-client";
import { cn } from "@/lib/utils";

const PERSONAS = [
  { id: "demo-admin", label: "Admin (L1 • All Access)" },
  { id: "demo-manager-talent", label: "HR Manager (L1 • Talent)" },
  { id: "demo-manager-finance", label: "Finance Manager (L1 • Finance)" },
  { id: "demo-analyst", label: "Analyst (L2 • Salary Masked)" },
  { id: "demo-analyst-l3", label: "HR Analyst (L3 • Region + NULL)" },
  { id: "demo-viewer", label: "Viewer (L3 • Files Only)" },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const qc = useQueryClient();
  const { theme, setTheme } = useTheme();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [persona, setPersona] = useState(getActivePersona());

  const { data: me } = useQuery({
    queryKey: ["me", persona],
    queryFn: api.getMe,
  });

  const role = me?.access_profile.role ?? "admin";
  const level = me?.access_profile.level ?? 1;
  const department = me?.access_profile.department ?? "all";

  const navItems = [
    { href: "/chat", label: "AI Analyst", icon: MessageSquare },
    { href: "/files", label: "Uploaded Files", icon: FileSpreadsheet },
    { href: "/reports", label: "Reports", icon: FileText },
    { href: "/templates", label: "Templates", icon: LayoutTemplate },
    { href: "/admin", label: "Governance Admin", icon: Shield },
    { href: "/settings", label: "Settings", icon: Settings },
  ];

  function handlePersonaChange(nextId: string) {
    setActivePersona(nextId);
    setPersona(nextId);
    qc.invalidateQueries();
    const label = PERSONAS.find((p) => p.id === nextId)?.label ?? nextId;
    toast.success(`Switched access profile to ${label}`);
  }

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between p-4">
      <div className="space-y-6">
        <div className="flex items-center justify-between px-2">
          <Link href="/chat" className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[var(--accent)] text-white shadow-sm">
              <Sparkles className="h-5 w-5" />
            </div>
            <div>
              <div className="text-sm font-semibold tracking-tight">InsightForge</div>
              <div className="text-[11px] text-[var(--text-muted)]">Governed AI Analyst</div>
            </div>
          </Link>
          <button
            className="lg:hidden rounded-lg p-1.5 text-[var(--text-muted)] hover:bg-[var(--surface-muted)]"
            onClick={() => setMobileOpen(false)}
            aria-label="Close navigation"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <nav className="space-y-1">
          {navItems.map((item) => {
            const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMobileOpen(false)}
                className={cn(
                  "flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors",
                  active
                    ? "bg-[var(--accent-soft)] text-[var(--accent)]"
                    : "text-[var(--text-muted)] hover:bg-[var(--surface-muted)] hover:text-[var(--text)]"
                )}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
      </div>

      <div className="space-y-3 border-t border-[var(--border)] pt-4">
        <div className="rounded-xl bg-[var(--surface-muted)] p-3 space-y-2">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
            Active Access Level
          </div>
          <select
            value={persona}
            onChange={(e) => handlePersonaChange(e.target.value)}
            className="w-full rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1.5 text-xs font-medium"
          >
            {PERSONAS.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
          <div className="flex flex-wrap gap-1.5">
            <Badge variant="accent" className="capitalize">
              {role}
            </Badge>
            <Badge>L{level}</Badge>
            <Badge className="capitalize">{department}</Badge>
          </div>
        </div>

        <Button
          variant="outline"
          size="sm"
          className="w-full"
          onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
        >
          {theme === "dark" ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
          {theme === "dark" ? "Switch to Light Mode" : "Switch to Dark Mode"}
        </Button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[var(--bg)]">
      <aside className="hidden w-64 shrink-0 border-r border-[var(--border)] bg-[var(--surface)] lg:block">
        {sidebarContent}
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div className="fixed inset-0 bg-black/40" onClick={() => setMobileOpen(false)} />
          <aside className="relative z-10 w-64 bg-[var(--surface)] shadow-xl">
            {sidebarContent}
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center justify-between border-b border-[var(--border)] bg-[var(--surface)] px-4 lg:hidden">
          <button
            className="rounded-lg p-1.5 text-[var(--text-muted)] hover:bg-[var(--surface-muted)]"
            onClick={() => setMobileOpen(true)}
            aria-label="Open navigation"
          >
            <Menu className="h-5 w-5" />
          </button>
          <span className="text-sm font-semibold">InsightForge</span>
          <div className="w-8" />
        </header>
        <main className="flex-1 overflow-y-auto">{children}</main>
      </div>
    </div>
  );
}
