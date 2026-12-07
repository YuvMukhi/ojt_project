"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock, Shield } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Badge, Button, Card, Input, Skeleton } from "@/components/ui/primitives";
import { api } from "@/lib/api-client";
import type { AccessProfile, DepartmentType, RoleType } from "@/lib/api-types";
import { cn } from "@/lib/utils";

type Tab = "users" | "policies" | "metrics" | "audit";

export default function AdminPage() {
  const qc = useQueryClient();
  const [tab, setTab] = useState<Tab>("users");
  const [auditStatus, setAuditStatus] = useState("");
  const [auditUser, setAuditUser] = useState("");

  // Quick metric creation form state
  const [metricName, setMetricName] = useState("");
  const [metricExpr, setMetricExpr] = useState("");
  const [metricDesc, setMetricDesc] = useState("");

  const { data: me } = useQuery({ queryKey: ["me"], queryFn: api.getMe });
  const isAdmin = me?.access_profile.role === "admin";

  const { data: users, isLoading: loadingUsers } = useQuery({
    queryKey: ["admin-users"],
    queryFn: api.listUsers,
    enabled: isAdmin && tab === "users",
  });

  const { data: policies } = useQuery({
    queryKey: ["admin-policies"],
    queryFn: api.listPolicies,
    enabled: isAdmin && tab === "policies",
  });

  const { data: metrics } = useQuery({
    queryKey: ["admin-metrics"],
    queryFn: api.listMetrics,
    enabled: isAdmin && tab === "metrics",
  });

  const { data: auditLogs } = useQuery({
    queryKey: ["admin-audit", auditStatus, auditUser],
    queryFn: () =>
      api.listAudit({
        status: auditStatus || undefined,
        user_id: auditUser.trim() || undefined,
      }),
    enabled: isAdmin && tab === "audit",
  });

  const updateUserMut = useMutation({
    mutationFn: ({
      userId,
      patch,
    }: {
      userId: string;
      patch: Partial<Pick<AccessProfile, "role" | "level" | "department" | "region">>;
    }) => api.updateUser(userId, patch),
    onSuccess: () => {
      toast.success("Access profile updated");
      qc.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const upsertMetricMut = useMutation({
    mutationFn: api.upsertMetric,
    onSuccess: () => {
      toast.success("Metric saved");
      setMetricName("");
      setMetricExpr("");
      setMetricDesc("");
      qc.invalidateQueries({ queryKey: ["admin-metrics"] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  if (me && !isAdmin) {
    return (
      <div className="mx-auto max-w-3xl p-6">
        <Card className="flex items-center gap-3 p-6 text-sm text-[var(--text-muted)]">
          <Lock className="h-5 w-5" />
          Admin privileges are required to view this page.
        </Card>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-6">
      <div className="flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[var(--accent-soft)] text-[var(--accent)]">
          <Shield className="h-5 w-5" />
        </div>
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Governance Admin</h1>
          <p className="text-sm text-[var(--text-muted)]">
            Manage user access profiles, SQL policies, semantic metrics, and full query audit logs.
          </p>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-[var(--border)] pb-3">
        {(["users", "policies", "metrics", "audit"] as Tab[]).map((t) => (
          <button
            key={t}
            onClick={() => setTab(t)}
            className={cn(
              "rounded-xl px-4 py-2 text-xs font-semibold capitalize transition-colors cursor-pointer",
              tab === t
                ? "bg-[var(--accent)] text-white"
                : "bg-[var(--surface-muted)] text-[var(--text-muted)] hover:text-[var(--text)]"
            )}
          >
            {t}
          </button>
        ))}
      </div>

      {/* USERS TAB */}
      {tab === "users" && (
        <Card className="overflow-x-auto">
          {loadingUsers ? (
            <div className="p-6">
              <Skeleton className="h-32 w-full" />
            </div>
          ) : (
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[var(--border)] bg-[var(--surface-muted)]/70 text-[var(--text-muted)]">
                <tr>
                  <th className="px-4 py-3">User</th>
                  <th className="px-4 py-3">Role</th>
                  <th className="px-4 py-3">Level</th>
                  <th className="px-4 py-3">Department</th>
                  <th className="px-4 py-3">Region</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border)]">
                {users?.map((u) => (
                  <tr key={u.user_id}>
                    <td className="px-4 py-3">
                      <div className="font-medium">{u.name || u.user_id}</div>
                      <div className="text-[var(--text-muted)]">{u.email}</div>
                    </td>
                    <td className="px-4 py-3">
                      <select
                        value={u.role}
                        onChange={(e) =>
                          updateUserMut.mutate({
                            userId: u.user_id,
                            patch: { role: e.target.value as RoleType },
                          })
                        }
                        className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1"
                      >
                        <option value="viewer">viewer</option>
                        <option value="analyst">analyst</option>
                        <option value="manager">manager</option>
                        <option value="admin">admin</option>
                      </select>
                    </td>
                    <td className="px-4 py-3">
                      <select
                        value={u.level}
                        onChange={(e) =>
                          updateUserMut.mutate({
                            userId: u.user_id,
                            patch: { level: Number(e.target.value) },
                          })
                        }
                        className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1"
                      >
                        <option value={1}>Level 1 (Highest)</option>
                        <option value={2}>Level 2 (Masked)</option>
                        <option value={3}>Level 3 (Restricted)</option>
                      </select>
                    </td>
                    <td className="px-4 py-3">
                      <select
                        value={u.department}
                        onChange={(e) =>
                          updateUserMut.mutate({
                            userId: u.user_id,
                            patch: { department: e.target.value as DepartmentType },
                          })
                        }
                        className="rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2 py-1"
                      >
                        <option value="none">none</option>
                        <option value="talent">talent</option>
                        <option value="finance">finance</option>
                        <option value="all">all</option>
                      </select>
                    </td>
                    <td className="px-4 py-3 text-[var(--text-muted)]">{u.region || "All"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      )}

      {/* POLICIES TAB */}
      {tab === "policies" && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {policies?.map((p) => (
            <Card key={p.id} className="space-y-2.5 p-5">
              <div className="flex items-center justify-between">
                <div className="text-sm font-semibold">{p.name}</div>
                <div className="flex gap-1.5">
                  <Badge variant="accent">{p.role}</Badge>
                  <Badge>L{p.level}</Badge>
                  <Badge>{p.department}</Badge>
                </div>
              </div>
              <div className="text-xs text-[var(--text-muted)]">
                <strong>Tables:</strong> {p.allowed_tables.join(", ") || "None"}
              </div>
              <div className="text-xs text-[var(--text-muted)]">
                <strong>Masked columns:</strong>{" "}
                {Object.keys(p.masked_columns).length
                  ? JSON.stringify(p.masked_columns)
                  : "None"}
              </div>
              <div className="text-xs text-[var(--text-muted)]">
                <strong>Row filters:</strong>{" "}
                {Object.keys(p.row_filter_template).length
                  ? JSON.stringify(p.row_filter_template)
                  : "None"}
              </div>
            </Card>
          ))}
        </div>
      )}

      {/* METRICS TAB */}
      {tab === "metrics" && (
        <div className="space-y-4">
          <Card className="space-y-3 p-5">
            <div className="text-sm font-semibold">Add or Update Semantic Metric</div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              <Input
                placeholder="Metric name (e.g. gross_margin)"
                value={metricName}
                onChange={(e) => setMetricName(e.target.value)}
              />
              <Input
                placeholder="SQL expression"
                value={metricExpr}
                onChange={(e) => setMetricExpr(e.target.value)}
              />
              <Input
                placeholder="Description"
                value={metricDesc}
                onChange={(e) => setMetricDesc(e.target.value)}
              />
            </div>
            <Button
              size="sm"
              disabled={!metricName.trim() || !metricExpr.trim() || upsertMetricMut.isPending}
              onClick={() =>
                upsertMetricMut.mutate({
                  name: metricName.trim(),
                  synonyms: [],
                  sql_expression: metricExpr.trim(),
                  description: metricDesc.trim(),
                })
              }
            >
              Save Metric
            </Button>
          </Card>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {metrics?.map((m) => (
              <Card key={m.id} className="space-y-1.5 p-4">
                <div className="flex items-center justify-between">
                  <span className="text-sm font-semibold">{m.name}</span>
                  {m.table_hint && <Badge>{m.table_hint}</Badge>}
                </div>
                <p className="text-xs text-[var(--text-muted)]">{m.description}</p>
                <code className="block overflow-x-auto rounded-lg bg-[var(--surface-muted)] p-2 text-[11px]">
                  {m.sql_expression}
                </code>
              </Card>
            ))}
          </div>
        </div>
      )}

      {/* AUDIT TAB */}
      {tab === "audit" && (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-3">
            <select
              value={auditStatus}
              onChange={(e) => setAuditStatus(e.target.value)}
              className="h-10 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-3 text-xs"
            >
              <option value="">All statuses</option>
              <option value="ok">ok</option>
              <option value="blocked">blocked</option>
              <option value="error">error</option>
            </select>
            <Input
              className="max-w-xs"
              placeholder="Filter by user_id..."
              value={auditUser}
              onChange={(e) => setAuditUser(e.target.value)}
            />
          </div>

          <Card className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[var(--border)] bg-[var(--surface-muted)]/70 text-[var(--text-muted)]">
                <tr>
                  <th className="px-4 py-3">Time</th>
                  <th className="px-4 py-3">User</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Question</th>
                  <th className="px-4 py-3">Rows / Latency</th>
                  <th className="px-4 py-3">Block / Error Reason</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border)]">
                {auditLogs?.map((log) => (
                  <tr key={log.id}>
                    <td className="whitespace-nowrap px-4 py-3 text-[var(--text-muted)]">
                      {new Date(log.created_at).toLocaleString()}
                    </td>
                    <td className="px-4 py-3 font-mono">{log.user_id}</td>
                    <td className="px-4 py-3">
                      <Badge
                        variant={
                          log.status === "ok"
                            ? "success"
                            : log.status === "blocked"
                            ? "warning"
                            : "danger"
                        }
                      >
                        {log.status}
                      </Badge>
                    </td>
                    <td className="max-w-xs truncate px-4 py-3">{log.question}</td>
                    <td className="whitespace-nowrap px-4 py-3">
                      {log.row_count} rows • {log.latency_ms}ms
                    </td>
                    <td className="max-w-xs truncate px-4 py-3 text-[var(--text-muted)]">
                      {log.block_reason || "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </div>
      )}
    </div>
  );
}
