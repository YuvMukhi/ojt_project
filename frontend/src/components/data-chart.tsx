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

const PALETTE = ["#0284C7", "#059669", "#D97706", "#0D9488", "#EA580C", "#475569"];

export function DataChart({ spec }: { spec: ChartSpec }) {
  if (!spec.data || spec.data.length === 0) return null;

  if (spec.type === "kpi") {
    const row = spec.data[0];
    return (
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {spec.y_keys.map((k, idx) => (
          <div
            key={k}
            className={`rounded-lg border p-4 ${
              idx % 2 === 0
                ? "border-sky-200 bg-sky-50/60"
                : "border-emerald-200 bg-emerald-50/60"
            }`}
          >
            <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-600">
              {k.replaceAll("_", " ")}
            </div>
            <div
              className={`mt-1 text-2xl font-bold ${
                idx % 2 === 0 ? "text-sky-700" : "text-emerald-700"
              }`}
            >
              {String(row[k] ?? "—")}
            </div>
          </div>
        ))}
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50/40 p-4">
      <div className="mb-3 text-xs font-semibold text-slate-700">{spec.title}</div>
      <div className="h-64 w-full">
        <ResponsiveContainer width="100%" height="100%">
          {spec.type === "line" ? (
            <LineChart data={spec.data}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
              <XAxis dataKey={spec.x_key || undefined} tick={{ fontSize: 11, fill: "#475569" }} />
              <YAxis tick={{ fontSize: 11, fill: "#475569" }} />
              <Tooltip />
              <Legend />
              {spec.y_keys.map((yk, i) => (
                <Line
                  key={yk}
                  type="monotone"
                  dataKey={yk}
                  stroke={PALETTE[i % PALETTE.length]}
                  strokeWidth={2.5}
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
                {spec.data.map((_, i) => (
                  <Cell key={i} fill={PALETTE[i % PALETTE.length]} />
                ))}
              </Pie>
              <Tooltip />
              <Legend />
            </PieChart>
          ) : (
            <BarChart data={spec.data}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
              <XAxis dataKey={spec.x_key || undefined} tick={{ fontSize: 11, fill: "#475569" }} />
              <YAxis tick={{ fontSize: 11, fill: "#475569" }} />
              <Tooltip />
              <Legend />
              {spec.y_keys.map((yk, i) => (
                <Bar
                  key={yk}
                  dataKey={yk}
                  fill={PALETTE[i % PALETTE.length]}
                  radius={[4, 4, 0, 0]}
                />
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  );
}
