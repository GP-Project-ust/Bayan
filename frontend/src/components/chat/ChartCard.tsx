"use client";

import React from "react";
import type { ChartPayload } from "@/types";
import { BarChart3 } from "lucide-react";

export interface ChartCardProps {
  chart?: ChartPayload | null;
  className?: string;
}

const CHART_PALETTE = [
  "var(--bayan-teal-700, #007681)",
  "var(--bayan-navy-800, #123255)",
  "var(--bayan-gold-600, #b5811a)",
  "var(--bayan-teal-500, #00a6b2)",
  "var(--bayan-navy-500, #2664a6)",
  "var(--bayan-gold-400, #e3b34c)",
];

function isValidBaseChart(chart?: ChartPayload | null): chart is ChartPayload & {
  labels: string[];
  values: number[];
} {
  if (!chart || typeof chart !== "object") return false;
  if (!chart.title || typeof chart.title !== "string") return false;
  if (!Array.isArray(chart.labels) || !Array.isArray(chart.values)) return false;
  if (chart.labels.length === 0 || chart.labels.length !== chart.values.length) return false;
  return chart.values.every((v) => typeof v === "number" && Number.isFinite(v));
}

function parseNumericLabels(labels: string[]): number[] | null {
  const parsed: number[] = [];
  for (const label of labels) {
    const trimmed = String(label ?? "").trim();
    if (!trimmed) return null;
    const n = Number(trimmed);
    if (!Number.isFinite(n)) return null;
    parsed.push(n);
  }
  return parsed;
}

function formatNumberDisplay(value: number): string {
  return Number.isInteger(value) ? String(value) : String(value);
}

function renderDataTable(chart: ChartPayload, labels: string[], values: number[]) {
  return (
    <details style={{ marginTop: 10 }}>
      <summary
        style={{
          cursor: "pointer",
          fontSize: 12.5,
          fontWeight: 600,
          color: "var(--bayan-teal-800, #00636d)",
        }}
      >
        عرض البيانات الرقمية للرسم
      </summary>
      <div className="cx-table-wrap" style={{ marginTop: 8 }}>
        <table className="cx-table" dir="rtl">
          <thead>
            <tr>
              <th scope="col">{chart.x_label || "الفئة"}</th>
              <th scope="col">{chart.y_label || chart.series_name || "القيمة"}</th>
            </tr>
          </thead>
          <tbody>
            {labels.map((label, idx) => (
              <tr key={`chart-row-${idx}`}>
                <td>{label}</td>
                <td className="is-num">{formatNumberDisplay(values[idx])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function BarSvg({ labels, values, title }: { labels: string[]; values: number[]; title: string }) {
  const width = 560;
  const height = 240;
  const padLeft = 56;
  const padRight = 24;
  const padTop = 24;
  const padBottom = 48;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const minVal = Math.min(0, ...values);
  const maxVal = Math.max(0, ...values);
  const span = maxVal - minVal || 1;
  const zeroY = padTop + (maxVal / span) * plotH;
  const step = plotW / labels.length;
  const barW = Math.min(48, Math.max(12, step * 0.56));

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={title}
      style={{
        width: "100%",
        maxHeight: 280,
        background: "var(--bayan-surface-app, #f8fafc)",
        border: "1px solid var(--bayan-border-subtle, #e2e8f0)",
        borderRadius: "var(--bayan-radius-sm, 6px)",
      }}
    >
      <line x1={padLeft} y1={zeroY} x2={width - padRight} y2={zeroY} stroke="#94a3b8" strokeWidth={1.2} />
      <line x1={padLeft} y1={padTop} x2={padLeft} y2={height - padBottom} stroke="#94a3b8" strokeWidth={1.2} />
      <text x={padLeft - 6} y={zeroY + 4} textAnchor="end" fontSize="11" fill="#475569">
        0
      </text>
      {values.map((val, idx) => {
        const x = padLeft + idx * step + (step - barW) / 2;
        const valY = padTop + ((maxVal - val) / span) * plotH;
        const rectY = val >= 0 ? valY : zeroY;
        const rectH = Math.max(2, Math.abs(zeroY - valY));
        const labelText = labels[idx].length > 14 ? `${labels[idx].slice(0, 13)}…` : labels[idx];
        return (
          <g key={`bar-${idx}`}>
            <rect
              x={x}
              y={rectY}
              width={barW}
              height={rectH}
              rx={3}
              fill={CHART_PALETTE[idx % CHART_PALETTE.length]}
            />
            <text
              x={x + barW / 2}
              y={val >= 0 ? rectY - 5 : rectY + rectH + 13}
              textAnchor="middle"
              fontSize="11"
              fill="#0f172a"
            >
              {formatNumberDisplay(val)}
            </text>
            <text
              x={x + barW / 2}
              y={height - 16}
              textAnchor="middle"
              fontSize="11"
              fill="#334155"
            >
              {labelText}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function LineSvg({ labels, values, title }: { labels: string[]; values: number[]; title: string }) {
  const width = 560;
  const height = 240;
  const padLeft = 56;
  const padRight = 28;
  const padTop = 24;
  const padBottom = 46;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const minVal = Math.min(0, ...values);
  const maxVal = Math.max(0, ...values);
  const span = maxVal - minVal || 1;
  const zeroY = padTop + (maxVal / span) * plotH;

  const points = values.map((val, idx) => {
    const x =
      values.length === 1 ? padLeft + plotW / 2 : padLeft + (idx / (values.length - 1)) * plotW;
    const y = padTop + ((maxVal - val) / span) * plotH;
    return { x, y, val, label: labels[idx] };
  });

  const polylinePoints = points.map((p) => `${p.x},${p.y}`).join(" ");

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={title}
      style={{
        width: "100%",
        maxHeight: 280,
        background: "var(--bayan-surface-app, #f8fafc)",
        border: "1px solid var(--bayan-border-subtle, #e2e8f0)",
        borderRadius: "var(--bayan-radius-sm, 6px)",
      }}
    >
      <line x1={padLeft} y1={zeroY} x2={width - padRight} y2={zeroY} stroke="#cbd5e1" strokeWidth={1} />
      <line x1={padLeft} y1={padTop} x2={padLeft} y2={height - padBottom} stroke="#94a3b8" strokeWidth={1.2} />
      {points.length > 1 && (
        <polyline
          fill="none"
          stroke="var(--bayan-teal-700, #007681)"
          strokeWidth={2.5}
          points={polylinePoints}
        />
      )}
      {points.map((pt, idx) => {
        const shortLbl = pt.label.length > 12 ? `${pt.label.slice(0, 11)}…` : pt.label;
        return (
          <g key={`pt-${idx}`}>
            <circle cx={pt.x} cy={pt.y} r={4.5} fill="var(--bayan-navy-900, #0a2342)" />
            <text x={pt.x} y={pt.y - 9} textAnchor="middle" fontSize="11" fill="#0f172a">
              {formatNumberDisplay(pt.val)}
            </text>
            <text x={pt.x} y={height - 16} textAnchor="middle" fontSize="11" fill="#334155">
              {shortLbl}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function PieSvg({ labels, values, title }: { labels: string[]; values: number[]; title: string }) {
  const total = values.reduce((acc, v) => acc + v, 0);
  const cx = 120;
  const cy = 110;
  const r = 82;
  let angle = -Math.PI / 2;

  return (
    <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 16 }}>
      <svg
        viewBox="0 0 240 220"
        role="img"
        aria-label={title}
        style={{
          width: 220,
          height: 200,
          background: "var(--bayan-surface-app, #f8fafc)",
          border: "1px solid var(--bayan-border-subtle, #e2e8f0)",
          borderRadius: "var(--bayan-radius-sm, 6px)",
        }}
      >
        {values.map((val, idx) => {
          const sliceAngle = (val / total) * Math.PI * 2;
          if (values.length === 1 || sliceAngle >= Math.PI * 1.9999) {
            return (
              <circle
                key={`pie-full-${idx}`}
                cx={cx}
                cy={cy}
                r={r}
                fill={CHART_PALETTE[idx % CHART_PALETTE.length]}
              />
            );
          }
          const x1 = cx + r * Math.cos(angle);
          const y1 = cy + r * Math.sin(angle);
          const endAngle = angle + sliceAngle;
          const x2 = cx + r * Math.cos(endAngle);
          const y2 = cy + r * Math.sin(endAngle);
          const largeArc = sliceAngle > Math.PI ? 1 : 0;
          const d = `M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${largeArc} 1 ${x2} ${y2} Z`;
          angle = endAngle;
          return (
            <path
              key={`pie-${idx}`}
              d={d}
              fill={CHART_PALETTE[idx % CHART_PALETTE.length]}
              stroke="#ffffff"
              strokeWidth={1.5}
            />
          );
        })}
      </svg>

      <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 6, flex: 1 }}>
        {labels.map((lbl, idx) => {
          const pct = Math.round((values[idx] / total) * 100);
          return (
            <li
              key={`legend-${idx}`}
              style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}
            >
              <span
                aria-hidden="true"
                style={{
                  width: 11,
                  height: 11,
                  borderRadius: 2,
                  background: CHART_PALETTE[idx % CHART_PALETTE.length],
                  flex: "0 0 auto",
                }}
              />
              <span>{lbl}:</span>
              <strong>{formatNumberDisplay(values[idx])}</strong>
              <span style={{ color: "var(--bayan-text-tertiary, #64748b)", fontSize: 11.5 }}>
                (نسبة عرض: {pct}%)
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function ScatterSvg({
  xNumeric,
  values,
  title,
}: {
  xNumeric: number[];
  values: number[];
  title: string;
}) {
  const width = 560;
  const height = 240;
  const padLeft = 56;
  const padRight = 28;
  const padTop = 24;
  const padBottom = 42;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const minX = Math.min(...xNumeric);
  const maxX = Math.max(...xNumeric);
  const spanX = maxX - minX || 1;
  const minY = Math.min(0, ...values);
  const maxY = Math.max(0, ...values);
  const spanY = maxY - minY || 1;

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={title}
      style={{
        width: "100%",
        maxHeight: 280,
        background: "var(--bayan-surface-app, #f8fafc)",
        border: "1px solid var(--bayan-border-subtle, #e2e8f0)",
        borderRadius: "var(--bayan-radius-sm, 6px)",
      }}
    >
      <line x1={padLeft} y1={height - padBottom} x2={width - padRight} y2={height - padBottom} stroke="#94a3b8" />
      <line x1={padLeft} y1={padTop} x2={padLeft} y2={height - padBottom} stroke="#94a3b8" />
      {values.map((yVal, idx) => {
        const cx = padLeft + ((xNumeric[idx] - minX) / spanX) * plotW;
        const cy = padTop + ((maxY - yVal) / spanY) * plotH;
        return (
          <g key={`sc-${idx}`}>
            <circle cx={cx} cy={cy} r={5} fill="var(--bayan-teal-700, #007681)" />
            <text x={cx} y={cy - 8} textAnchor="middle" fontSize="10.5" fill="#0f172a">
              ({formatNumberDisplay(xNumeric[idx])}, {formatNumberDisplay(yVal)})
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export function ChartCard({ chart, className = "" }: ChartCardProps) {
  if (!chart || typeof chart !== "object") return null;

  if (!isValidBaseChart(chart)) {
    return (
      <section
        className={`cx-results ${className}`.trim()}
        dir="rtl"
        role="region"
        aria-label="رسم بياني"
        style={{ marginTop: 12 }}
      >
        <div className="cx-results-head">
          <span className="cx-results-title">
            <BarChart3 size={16} aria-hidden="true" />
            {chart.title || "الرسم البياني"}
          </span>
        </div>
        <p style={{ margin: "8px 0 0", fontSize: 13, color: "var(--bayan-text-secondary, #475569)" }}>
          بيانات الرسم البياني غير مكتملة أو غير صالحة للعرض.
        </p>
      </section>
    );
  }

  const { labels, values } = chart;
  const pieValid =
    chart.chart_type !== "pie" ||
    (values.every((v) => v >= 0) && values.reduce((a, b) => a + b, 0) > 0);
  const scatterX = chart.chart_type === "scatter" ? parseNumericLabels(labels) : null;

  return (
    <section
      className={`cx-results ${className}`.trim()}
      dir="rtl"
      role="region"
      aria-label={chart.title}
      style={{ marginTop: 12 }}
    >
      <div className="cx-results-head">
        <span className="cx-results-title">
          <BarChart3 size={16} aria-hidden="true" />
          {chart.title}
        </span>
        {chart.series_name && <span className="cx-results-count">{chart.series_name}</span>}
      </div>

      <div style={{ marginTop: 10 }}>
        {chart.chart_type === "bar" && <BarSvg labels={labels} values={values} title={chart.title} />}
        {chart.chart_type === "line" && <LineSvg labels={labels} values={values} title={chart.title} />}
        {chart.chart_type === "pie" &&
          (pieValid ? (
            <PieSvg labels={labels} values={values} title={chart.title} />
          ) : (
            <p style={{ margin: 0, fontSize: 13, color: "var(--bayan-text-secondary, #475569)" }}>
              لا يمكن عرض الرسم الدائري لوجود قيم سالبة أو مجموع صفري؛ راجع الجدول أدناه.
            </p>
          ))}
        {chart.chart_type === "scatter" &&
          (scatterX ? (
            <ScatterSvg xNumeric={scatterX} values={values} title={chart.title} />
          ) : (
            <p style={{ margin: 0, fontSize: 13, color: "var(--bayan-text-secondary, #475569)" }}>
              يمثل المحور الأفقي تسميات فئوية غير رقمية في هذه العينة؛ تُعرض القيم كما وردت في الجدول أدناه دون افتراض إحداثيات رقمية.
            </p>
          ))}
      </div>

      {renderDataTable(chart, labels, values)}
    </section>
  );
}
