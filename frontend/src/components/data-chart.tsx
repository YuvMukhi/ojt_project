"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { ChartSpec } from "@/lib/api";

const PALETTE = ["#0F4C81", "#046A38", "#007CB0", "#53565A", "#0097A9", "#86BC25"];

export function DataChart({ spec }: { spec: ChartSpec }) {
  if (!spec.data || spec.data.length === 0) return null;

  if (spec.type === "kpi") {
    const row = spec.data[0];
    return (
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {spec.y_keys.map((k) => (
          <div key={k} className="rounded-md border border-[var(--border)] bg-[var(--surface-subtle)] p-4">
            <div className="text-[11px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">
              {k.replaceAll("_", " ")}
            </div>
            <div className="mt-1 text-2xl font-semibold text-[var(--accent)]">
              {String(row[k] ?? "—")}
            </div>
          </div>
        ))}
      </div>
    );
  }

  return (
    <div className="rounded-md border border-[var(--border)] bg-white p-4">
      <div className="mb-3 text-xs font-semibold text-[var(--text-muted)]">{spec.title}</div>
      <div className="h-64 w-full">
        <ResponsiveContainer width="100%" height="100%">
          {spec.type === "line" ? (
            <LineChart data={spec.data}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E5EA" />
              <XAxis dataKey={spec.x_key || undefined} tick={{ fontSize: 11 }} />
              <YAxis tick={{ fontSize: 11 }} />
              <Tooltip />
              <Legend />
              {spec.y_keys.map((yk, i) => (
                <Line key={yk} type="monotone" dataKey={yk} stroke={PALETTE[i % PALETTE.length]} strokeWidth={2} />
              ))}
            </LineChart>
          ) : spec.type === "pie" ? (
            <PieChart>
              <Pie data={spec.data} dataKey={spec.y_keys[0]} nameKey={spec.x_key || "name"} cx="50%" cy="50%" outerRadius={85} label>
                {spec.data.map((_, i) => (
                  <Cell key={i} fill={PALETTE[i % PALETTE.length]} />
                ))}
              </Pie>
              <Tooltip />
              <Legend />
            </PieChart>
          ) : (
            <BarChart data={spec.data}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E5EA" />
              <XAxis dataKey={spec.x_key || undefined} tick={{ fontSize: 11 }} />
              <YAxis tick={{ fontSize: 11 }} />
              <Tooltip />
              <Legend />
              {spec.y_keys.map((yk, i) => (
                <Bar key={yk} dataKey={yk} fill={PALETTE[i % PALETTE.length]} radius={[3, 3, 0, 0]} />
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  );
}
