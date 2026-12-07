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
            className={`rounded-xl border p-5 ${
              idx % 2 === 0
                ? "border-sky-200/80 bg-gradient-to-br from-sky-50/90 to-white"
                : "border-emerald-200/80 bg-gradient-to-br from-emerald-50/90 to-white"
            }`}
          >
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              {k.replaceAll("_", " ")}
            </div>
            <div
              className={`mt-1.5 font-display text-3xl font-bold tabular-nums ${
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
    <div className="rounded-xl border border-slate-200/80 bg-slate-50/40 p-5">
      <div className="mb-4 flex items-center justify-between">
        <span className="text-xs font-semibold text-slate-700">{spec.title}</span>
        <span className="rounded-full bg-white px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-slate-500 ring-1 ring-slate-200">
          {spec.type} chart
        </span>
      </div>
      <div className="h-72 w-full">
        <ResponsiveContainer width="100%" height="100%">
          {spec.type === "line" ? (
            <LineChart data={spec.data}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
              <XAxis
                dataKey={spec.x_key || undefined}
                tick={{ fontSize: 11, fill: "#64748B" }}
                axisLine={{ stroke: "#CBD5E1" }}
                tickLine={false}
              />
              <YAxis
                tick={{ fontSize: 11, fill: "#64748B" }}
                axisLine={false}
                tickLine={false}
              />
              <Tooltip
                contentStyle={{
                  borderRadius: "10px",
                  border: "1px solid #E2E8F0",
                  boxShadow: "0 8px 24px -8px rgba(15,23,42,0.12)",
                  fontSize: "12px",
                }}
              />
              <Legend wrapperStyle={{ fontSize: "12px" }} />
              {spec.y_keys.map((yk, i) => (
                <Line
                  key={yk}
                  type="monotone"
                  dataKey={yk}
                  stroke={PALETTE[i % PALETTE.length]}
                  strokeWidth={2.5}
                  dot={{ r: 3.5, strokeWidth: 2, fill: "#fff" }}
                  activeDot={{ r: 5 }}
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
                innerRadius={48}
                outerRadius={92}
                paddingAngle={2}
                label
              >
                {spec.data.map((_, i) => (
                  <Cell key={i} fill={PALETTE[i % PALETTE.length]} />
                ))}
              </Pie>
              <Tooltip
                contentStyle={{
                  borderRadius: "10px",
                  border: "1px solid #E2E8F0",
                  fontSize: "12px",
                }}
              />
              <Legend wrapperStyle={{ fontSize: "12px" }} />
            </PieChart>
          ) : (
            <BarChart data={spec.data}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
              <XAxis
                dataKey={spec.x_key || undefined}
                tick={{ fontSize: 11, fill: "#64748B" }}
                axisLine={{ stroke: "#CBD5E1" }}
                tickLine={false}
              />
              <YAxis
                tick={{ fontSize: 11, fill: "#64748B" }}
                axisLine={false}
                tickLine={false}
              />
              <Tooltip
                cursor={{ fill: "rgba(2, 132, 199, 0.06)" }}
                contentStyle={{
                  borderRadius: "10px",
                  border: "1px solid #E2E8F0",
                  boxShadow: "0 8px 24px -8px rgba(15,23,42,0.12)",
                  fontSize: "12px",
                }}
              />
              <Legend wrapperStyle={{ fontSize: "12px" }} />
              {spec.y_keys.map((yk, i) => (
                <Bar
                  key={yk}
                  dataKey={yk}
                  fill={PALETTE[i % PALETTE.length]}
                  radius={[6, 6, 0, 0]}
                  maxBarSize={48}
                />
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  );
}
