"use client";

import { useQuery } from "@tanstack/react-query";
import { Monitor, Moon, Sun, User } from "lucide-react";
import { useTheme } from "next-themes";

import { Badge, Button, Card } from "@/components/ui/primitives";
import { api } from "@/lib/api-client";

export default function SettingsPage() {
  const { theme, setTheme } = useTheme();
  const { data: me } = useQuery({ queryKey: ["me"], queryFn: api.getMe });

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
        <p className="text-sm text-[var(--text-muted)]">
          Inspect your verified identity, governance access profile, and appearance preferences.
        </p>
      </div>

      <Card className="space-y-4 p-6">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[var(--accent-soft)] text-[var(--accent)]">
            <User className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-semibold">{me?.name || "Loading..."}</div>
            <div className="text-xs text-[var(--text-muted)]">{me?.email}</div>
          </div>
        </div>

        {me && (
          <div className="grid grid-cols-2 gap-3 rounded-xl bg-[var(--surface-muted)]/60 p-4 text-xs sm:grid-cols-4">
            <div>
              <div className="text-[var(--text-muted)]">Role</div>
              <Badge variant="accent" className="mt-1 capitalize">
                {me.access_profile.role}
              </Badge>
            </div>
            <div>
              <div className="text-[var(--text-muted)]">Access Level</div>
              <Badge className="mt-1">Level {me.access_profile.level}</Badge>
            </div>
            <div>
              <div className="text-[var(--text-muted)]">Department</div>
              <Badge className="mt-1 capitalize">{me.access_profile.department}</Badge>
            </div>
            <div>
              <div className="text-[var(--text-muted)]">Region</div>
              <Badge className="mt-1">{me.access_profile.region || "All"}</Badge>
            </div>
          </div>
        )}
      </Card>

      <Card className="space-y-4 p-6">
        <div className="text-sm font-semibold">Appearance</div>
        <div className="flex flex-wrap gap-2">
          <Button
            variant={theme === "light" ? "primary" : "outline"}
            size="sm"
            onClick={() => setTheme("light")}
          >
            <Sun className="h-4 w-4" /> Light
          </Button>
          <Button
            variant={theme === "dark" ? "primary" : "outline"}
            size="sm"
            onClick={() => setTheme("dark")}
          >
            <Moon className="h-4 w-4" /> Dark
          </Button>
          <Button
            variant={theme === "system" ? "primary" : "outline"}
            size="sm"
            onClick={() => setTheme("system")}
          >
            <Monitor className="h-4 w-4" /> System
          </Button>
        </div>
      </Card>
    </div>
  );
}
