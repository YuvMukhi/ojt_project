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

import type { ChartSpec } from "@/lib/api-types";

const COLORS = ["#4f46e5", "#0ea5e9", "#10b981", "#f59e0b", "#ec4899", "#8b5cf6"];

export function ChartRenderer({ spec }: { spec: ChartSpec }) {
  if (!spec.data || spec.data.length === 0) return null;

  if (spec.type === "kpi") {
    const row = spec.data[0];
    return (
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {spec.y_keys.map((key) => (
          <div
            key={key}
            className="rounded-xl border border-[var(--border)] bg-[var(--surface-muted)]/60 p-4"
          >
            <div className="text-xs font-medium uppercase tracking-wider text-[var(--text-muted)]">
              {key.replaceAll("_", " ")}
            </div>
            <div className="mt-1 text-2xl font-bold text-[var(--accent)]">
              {String(row[key] ?? "—")}
            </div>
          </div>
        ))}
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
      <div className="mb-3 text-xs font-semibold text-[var(--text-muted)]">{spec.title}</div>
      <div className="h-64 w-full">
        <ResponsiveContainer width="100%" height="100%">
          {spec.type === "line" ? (
            <LineChart data={spec.data}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
              <XAxis dataKey={spec.x_key || undefined} tick={{ fontSize: 11 }} />
              <YAxis tick={{ fontSize: 11 }} />
              <Tooltip />
              <Legend />
              {spec.y_keys.map((yk, idx) => (
                <Line
                  key={yk}
                  type="monotone"
                  dataKey={yk}
                  stroke={COLORS[idx % COLORS.length]}
                  strokeWidth={2}
                  dot={{ r: 3 }}
                />
              ))}
            </LineChart>
          ) : spec.type === "pie" ? (
            <PieChart>
              <Pie
                data={spec.data}
                dataKey={spec.y_keys[0]}
                nameKey={spec.x_key || "name"}
                cx="50%"
                cy="50%"
                outerRadius={88}
                label
              >
                {spec.data.map((_, idx) => (
                  <Cell key={idx} fill={COLORS[idx % COLORS.length]} />
                ))}
              </Pie>
              <Tooltip />
              <Legend />
            </PieChart>
          ) : (
            <BarChart data={spec.data}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
              <XAxis dataKey={spec.x_key || undefined} tick={{ fontSize: 11 }} />
              <YAxis tick={{ fontSize: 11 }} />
              <Tooltip />
              <Legend />
              {spec.y_keys.map((yk, idx) => (
                <Bar
                  key={yk}
                  dataKey={yk}
                  fill={COLORS[idx % COLORS.length]}
                  radius={[6, 6, 0, 0]}
                />
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  );
}
