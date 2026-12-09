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

// Plum, marigold, moss, coral, magenta, umber: no blues
const PALETTE = ["#5b2a86", "#f2a93b", "#2f7d5b", "#d4482b", "#b83280", "#8a6a55"];

const AXIS_TICK = { fontSize: 11, fill: "#6c5f78" };
const TOOLTIP_STYLE = {
  borderRadius: "10px",
  border: "1px solid #e3dce8",
  boxShadow: "0 12px 28px -12px rgba(42,21,64,0.3)",
  fontSize: "12px",
  color: "#1e1226",
};

export function DataChart({ spec }: { spec: ChartSpec }) {
  if (!spec.data || spec.data.length === 0) return null;

  if (spec.type === "kpi") {
    const row = spec.data[0];
    return (
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {spec.y_keys.map((k, idx) => (
          <div
            key={k}
            className={`rounded-xl p-5 ${
              idx % 2 === 0 ? "bg-plum-900 text-white" : "bg-gold-100 text-ink"
            }`}
          >
            <div
              className={`text-sm font-medium capitalize ${
                idx % 2 === 0 ? "text-plum-200" : "text-gold-600"
              }`}
            >
              {k.replaceAll("_", " ")}
            </div>
            <div className="mt-1.5 font-display text-4xl font-bold tabular-nums">
              {String(row[k] ?? "—")}
            </div>
          </div>
        ))}
      </div>
    );
  }

  return (
    <figure className="rounded-xl border border-line bg-paper p-5">
      <figcaption className="mb-4 flex items-center justify-between gap-3">
        <span className="font-display text-sm font-semibold text-ink">{spec.title}</span>
        <span className="rounded-md bg-plum-50 px-2 py-0.5 text-xs font-medium capitalize text-plum-700">
          {spec.type} chart
        </span>
      </figcaption>
      <div className="h-72 w-full">
        <ResponsiveContainer width="100%" height="100%">
          {spec.type === "line" ? (
            <LineChart data={spec.data}>
              <CartesianGrid strokeDasharray="2 4" stroke="#e3dce8" vertical={false} />
              <XAxis
                dataKey={spec.x_key || undefined}
                tick={AXIS_TICK}
                axisLine={{ stroke: "#cdc2d6" }}
                tickLine={false}
              />
              <YAxis tick={AXIS_TICK} axisLine={false} tickLine={false} />
              <Tooltip contentStyle={TOOLTIP_STYLE} />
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
                stroke="#fff"
                label
              >
                {spec.data.map((_, i) => (
                  <Cell key={i} fill={PALETTE[i % PALETTE.length]} />
                ))}
              </Pie>
              <Tooltip contentStyle={TOOLTIP_STYLE} />
              <Legend wrapperStyle={{ fontSize: "12px" }} />
            </PieChart>
          ) : (
            <BarChart data={spec.data}>
              <CartesianGrid strokeDasharray="2 4" stroke="#e3dce8" vertical={false} />
              <XAxis
                dataKey={spec.x_key || undefined}
                tick={AXIS_TICK}
                axisLine={{ stroke: "#cdc2d6" }}
                tickLine={false}
              />
              <YAxis tick={AXIS_TICK} axisLine={false} tickLine={false} />
              <Tooltip cursor={{ fill: "rgba(91, 42, 134, 0.06)" }} contentStyle={TOOLTIP_STYLE} />
              <Legend wrapperStyle={{ fontSize: "12px" }} />
              {spec.y_keys.map((yk, i) => (
                <Bar
                  key={yk}
                  dataKey={yk}
                  fill={PALETTE[i % PALETTE.length]}
                  radius={[5, 5, 0, 0]}
                  maxBarSize={48}
                />
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </figure>
  );
}
