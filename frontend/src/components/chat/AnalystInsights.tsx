"use client";

import { useId } from "react";
import type { AnalysisPayload, ChartPayload } from "@/types";

type Props = {
  analysis?: AnalysisPayload | null;
  chart?: ChartPayload | null;
};

/** لوحة ألوان متناسقة مع هوية بيان: تيل عميق، أزرق بحري، ولمسات دافئة. */
const PALETTE = [
  "#007681",
  "#1E7FA0",
  "#2FA7A0",
  "#E9A23B",
  "#4F6FB0",
  "#4F9D76",
  "#D9614C",
  "#8B6FA8",
];

export const CHART_TYPE_LABELS: Record<ChartPayload["chart_type"], string> = {
  bar: "أعمدة",
  line: "خط زمني",
  pie: "توزيع دائري",
  scatter: "مبعثر",
};

const numberFormat = new Intl.NumberFormat("ar", { maximumFractionDigits: 2 });

const METRIC_LABELS: Record<string, string> = {
  count: "عدد القيم",
  sum: "المجموع",
  mean: "المتوسط",
  median: "الوسيط",
  min: "الحد الأدنى",
  max: "الحد الأعلى",
  stdev: "الانحراف المعياري",
  period_count: "عدد الفترات",
};

function metricLabel(key: string, labels?: Record<string, string>) {
  if (key === "row_count") return "عدد الصفوف";
  if (key === "trend.period_count") return "عدد الفترات الزمنية";
  const split = key.lastIndexOf(".");
  if (split < 1) return labels?.[key] || key;
  const column = key.slice(0, split);
  const metric = key.slice(split + 1);
  const base = labels?.[key] || labels?.[column] || column;
  return METRIC_LABELS[metric] ? `${METRIC_LABELS[metric]} · ${base}` : key;
}

function displayValue(value: number | string) {
  if (typeof value === "number") return Number.isFinite(value) ? numberFormat.format(value) : "—";
  return value;
}

export function hasRenderableChart(chart: ChartPayload | null | undefined) {
  if (!chart || !Array.isArray(chart.labels) || !Array.isArray(chart.values)
    || chart.labels.length !== chart.values.length) return false;
  const points = chart.labels.map((label, index) => ({ label, value: chart.values?.[index] }));
  if (points.some((point) => typeof point.label !== "string"
    || typeof point.value !== "number" || !Number.isFinite(point.value))) return false;
  if (chart.chart_type === "bar") return points.length > 0;
  if (chart.chart_type === "line") return points.length >= 2;
  if (chart.chart_type === "scatter") return points.length >= 2
    && points.every((point) => point.label.trim() !== "" && Number.isFinite(Number(point.label)));
  if (chart.chart_type === "pie") return points.length >= 2
    && points.every((point) => Number(point.value) >= 0)
    && points.filter((point) => Number(point.value) > 0).length >= 2
    && points.reduce((sum, point) => sum + Number(point.value), 0) > 0;
  return false;
}

function truncateLabel(value: string, max = 24) {
  return value.length > max ? `${value.slice(0, max).trimEnd()}…` : value;
}

function metricRank(key: string) {
  if (key === "row_count") return 0;
  const metric = key.slice(key.lastIndexOf(".") + 1);
  const order: Record<string, number> = {
    mean: 1, sum: 2, median: 3, min: 4, max: 5, count: 6, stdev: 7, period_count: 8,
  };
  return order[metric] ?? 9;
}

/** Compute readable round tick values instead of raw fractions such as 27.25. */
function niceScale(minValue: number, maxValue: number, includeZero = true) {
  let min = includeZero ? Math.min(0, minValue) : minValue;
  let max = includeZero ? Math.max(0, maxValue) : maxValue;
  if (min === max) {
    if (max === 0) {
      min = includeZero ? 0 : -1;
      max = 1;
    } else {
      const pad = Math.abs(max) * 0.1 || 1;
      min = includeZero ? Math.min(0, maxValue - pad) : minValue - pad;
      max = maxValue + pad;
    }
  }
  const rough = (max - min) / 4 || 1;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const normalized = rough / magnitude;
  const factor = normalized <= 1 ? 1
    : normalized <= 1.25 ? 1.25
      : normalized <= 1.5 ? 1.5
        : normalized <= 2 ? 2
          : normalized <= 2.5 ? 2.5
            : normalized <= 3 ? 3
              : normalized <= 4 ? 4
                : normalized <= 5 ? 5 : 10;
  const step = factor * magnitude;
  const niceMin = Math.floor(min / step) * step;
  let niceMax = Math.ceil(max / step) * step;
  if (niceMax === niceMin) niceMax = niceMin + step;
  const intervals = Math.max(1, Math.round((niceMax - niceMin) / step));
  const ticks = Array.from({ length: intervals + 1 }, (_, index) => niceMin + index * step);
  return { min: niceMin, max: niceMax, ticks };
}

export function ChartView({ chart }: { chart: ChartPayload }) {
  const rawId = useId();
  const id = rawId.replace(/[^a-zA-Z0-9_-]/g, "");
  const titleId = `chart-title-${id}`;
  const descId = `chart-desc-${id}`;
  const barGradientId = `bar-gradient-${id}`;
  const barAccentId = `bar-accent-${id}`;
  const barNegativeId = `bar-negative-${id}`;
  const areaGradientId = `area-gradient-${id}`;

  const labels = Array.isArray(chart.labels) ? chart.labels : [];
  const values = Array.isArray(chart.values) ? chart.values : [];
  const points = labels.flatMap((label, index) => {
    const value = values[index];
    return typeof label === "string" && typeof value === "number" && Number.isFinite(value)
      ? [{ label, value }]
      : [];
  });

  if (points.length < 1 || points.length !== labels.length || labels.length !== values.length) return null;

  const svgTitle = <title id={titleId}>{chart.title}</title>;
  const svgDescription = (
    <desc id={descId}>
      {`${chart.x_label || "الفئة"}، ${chart.y_label || chart.series_name || "القيمة"}`}
    </desc>
  );
  const axisCaption = (
    <div className="cx-chart-axis-row">
      <span>الفئة: {chart.x_label || "الفئة"}</span>
      <span>القيمة: {chart.y_label || chart.series_name || "القيمة"}</span>
    </div>
  );

  if (chart.chart_type === "bar") {
    const width = 760;
    const left = 220;
    const right = 78;
    const top = 22;
    const rowHeight = 42;
    const bottom = 44;
    const plotWidth = width - left - right;
    const height = top + points.length * rowHeight + bottom;
    const scale = niceScale(
      Math.min(...points.map((point) => point.value)),
      Math.max(...points.map((point) => point.value)),
    );
    const minValue = scale.min;
    const maxValue = scale.max;
    const range = maxValue - minValue || 1;
    const zeroX = left + ((0 - minValue) / range) * plotWidth;
    const highest = Math.max(...points.map((point) => point.value));
    const barHeight = 24;

    return (
      <div className="cx-chart-frame">
        <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-labelledby={`${titleId} ${descId}`}>
          {svgTitle}{svgDescription}
          <defs>
            <linearGradient id={barGradientId} x1="0" y1="0" x2="1" y2="0">
              <stop offset="0%" stopColor="#00636D" />
              <stop offset="100%" stopColor="#2FA7A0" />
            </linearGradient>
            <linearGradient id={barAccentId} x1="0" y1="0" x2="1" y2="0">
              <stop offset="0%" stopColor="#C9781D" />
              <stop offset="100%" stopColor="#F2BC63" />
            </linearGradient>
            <linearGradient id={barNegativeId} x1="0" y1="0" x2="1" y2="0">
              <stop offset="0%" stopColor="#B84B38" />
              <stop offset="100%" stopColor="#E07A66" />
            </linearGradient>
          </defs>

          {scale.ticks.map((value, index) => {
            const x = left + ((value - minValue) / range) * plotWidth;
            return (
              <g key={`${value}-${index}`}>
                <line
                  x1={x} y1={top - 4} x2={x} y2={height - bottom + 2}
                  stroke={index === 0 ? "#CBD5E1" : "#E8EFF2"}
                  strokeDasharray={index === 0 ? undefined : "3 5"}
                />
                <text x={x} y={height - 14} textAnchor="middle" className="cx-chart-tick">
                  {numberFormat.format(value)}
                </text>
              </g>
            );
          })}

          {points.map((point, index) => {
            const rowY = top + index * rowHeight;
            const y = rowY + 7;
            const valueX = left + ((point.value - minValue) / range) * plotWidth;
            const barX = Math.min(zeroX, valueX);
            const barWidth = Math.max(2, Math.abs(valueX - zeroX));
            const isHighest = point.value === highest && highest > 0;
            const fill = point.value < 0
              ? `url(#${barNegativeId})`
              : isHighest
                ? `url(#${barAccentId})`
                : `url(#${barGradientId})`;
            const labelX = point.value >= 0 ? valueX + 10 : valueX - 10;
            return (
              <g key={`${point.label}-${index}`}>
                <text
                  x={left - 16} y={y + 16} textAnchor="start" direction="rtl" unicodeBidi="plaintext"
                  className="cx-chart-category"
                >
                  {truncateLabel(point.label)}
                </text>
                <rect x={left} y={y} width={plotWidth} height={barHeight} rx={8} fill="#F3F7F8" />
                <rect x={barX} y={y} width={barWidth} height={barHeight} rx={8} fill={fill}>
                  <title>{`${point.label}: ${numberFormat.format(point.value)}`}</title>
                </rect>
                <text
                  x={Math.max(left + 2, Math.min(width - 8, labelX))}
                  y={y + 16}
                  textAnchor={point.value >= 0 ? "start" : "end"}
                  className="cx-chart-value"
                >
                  {numberFormat.format(point.value)}
                </text>
              </g>
            );
          })}

          {minValue < 0 && maxValue > 0 && (
            <line x1={zeroX} y1={top - 2} x2={zeroX} y2={height - bottom + 2} stroke="#94A3B8" strokeWidth="1.2" />
          )}
        </svg>
        {axisCaption}
      </div>
    );
  }

  if (chart.chart_type === "line" || chart.chart_type === "scatter") {
    const width = 760;
    const height = 340;
    const left = 68;
    const right = 28;
    const top = 28;
    const bottom = 66;
    const plotWidth = width - left - right;
    const plotHeight = height - top - bottom;
    const scatterPoints = chart.chart_type === "scatter"
      ? points.flatMap((point) => {
        const x = Number(point.label);
        return Number.isFinite(x) ? [{ ...point, x }] : [];
      })
      : points.map((point, index) => ({ ...point, x: index }));
    if (scatterPoints.length < (chart.chart_type === "scatter" ? 2 : 1)) return null;

    const xScale = niceScale(
      Math.min(...scatterPoints.map((point) => point.x)),
      Math.max(...scatterPoints.map((point) => point.x)),
      false,
    );
    const yScale = niceScale(
      Math.min(...scatterPoints.map((point) => point.value)),
      Math.max(...scatterPoints.map((point) => point.value)),
      true,
    );
    const minX = xScale.min;
    const maxX = xScale.max;
    const xRange = maxX - minX || 1;
    const minY = yScale.min;
    const maxY = yScale.max;
    const yRange = maxY - minY || 1;

    const coords = scatterPoints.map((point, index) => ({
      ...point,
      px: left + ((point.x - minX) / xRange) * plotWidth,
      py: top + plotHeight - ((point.value - minY) / yRange) * plotHeight,
      index,
    }));
    const visibleIndexes = coords.length <= 8
      ? new Set(coords.map((point) => point.index))
      : new Set([0, coords.length - 1, ...Array.from({ length: 5 }, (_, index) => Math.round((index + 1) * (coords.length - 1) / 6))]);
    const showValueLabels = chart.chart_type === "line" && coords.length <= 8;
    const lastIndex = coords.length - 1;
    const baselineY = top + plotHeight;
    const areaPoints = coords.length > 0
      ? `${coords[0].px},${baselineY} ${coords.map((point) => `${point.px},${point.py}`).join(" ")} ${coords[lastIndex].px},${baselineY}`
      : "";

    return (
      <div className="cx-chart-frame">
        <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-labelledby={`${titleId} ${descId}`}>
          {svgTitle}{svgDescription}
          <defs>
            <linearGradient id={areaGradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#2FA7A0" stopOpacity="0.34" />
              <stop offset="100%" stopColor="#2FA7A0" stopOpacity="0.02" />
            </linearGradient>
          </defs>

          {yScale.ticks.map((value, index) => {
            const y = top + plotHeight - ((value - minY) / yRange) * plotHeight;
            return (
              <g key={`${value}-${index}`}>
                <line
                  x1={left} y1={y} x2={width - right} y2={y}
                  stroke={index === 0 ? "#CBD5E1" : "#E8EFF2"}
                  strokeDasharray={index === 0 ? undefined : "3 5"}
                />
                <text x={left - 12} y={y + 4} textAnchor="end" className="cx-chart-tick">
                  {numberFormat.format(value)}
                </text>
              </g>
            );
          })}

          {chart.chart_type === "scatter" && xScale.ticks.map((value, index) => {
            const x = left + ((value - minX) / xRange) * plotWidth;
            return (
              <g key={`x-${value}-${index}`}>
                <line
                  x1={x} y1={top} x2={x} y2={baselineY}
                  stroke="#EDF2F5" strokeDasharray="3 5"
                />
                <text x={x} y={baselineY + 22} textAnchor="middle" className="cx-chart-tick">
                  {numberFormat.format(value)}
                </text>
              </g>
            );
          })}

          <line x1={left} y1={top} x2={left} y2={baselineY} stroke="#CBD5E1" />
          <line x1={left} y1={baselineY} x2={width - right} y2={baselineY} stroke="#CBD5E1" />

          {chart.chart_type === "line" && coords.length > 0 && (
            <>
              <polygon points={areaPoints} fill={`url(#${areaGradientId})`} />
              <polyline
                points={coords.map((point) => `${point.px},${point.py}`).join(" ")}
                fill="none" stroke="#007681" strokeWidth="3"
                strokeLinecap="round" strokeLinejoin="round"
              />
            </>
          )}

          {coords.map((point) => {
            const isLast = point.index === lastIndex;
            return (
              <circle
                key={`${point.label}-${point.index}`}
                cx={point.px} cy={point.py}
                r={isLast ? 5.5 : chart.chart_type === "line" ? 4.2 : 5.2}
                fill={isLast ? "#E9A23B" : "#FFFFFF"}
                stroke={isLast ? "#FFFFFF" : "#007681"}
                strokeWidth={isLast ? 2.4 : 2.4}
              >
                <title>{`${point.label}: ${numberFormat.format(point.value)}`}</title>
              </circle>
            );
          })}

          {showValueLabels && coords.map((point) => (
            <text
              key={`value-${point.index}`}
              x={Math.max(left + 16, Math.min(width - right - 16, point.px))}
              y={Math.max(top + 12, point.py - 11)}
              textAnchor="middle" className="cx-chart-value"
            >
              {numberFormat.format(point.value)}
            </text>
          ))}

          {chart.chart_type === "line" && coords.filter((point) => visibleIndexes.has(point.index)).map((point) => (
            <text
              key={`label-${point.index}`}
              x={point.px} y={baselineY + 22} textAnchor="middle" className="cx-chart-tick"
            >
              {truncateLabel(point.label, 14)}
            </text>
          ))}
        </svg>
        {axisCaption}
      </div>
    );
  }

  if (chart.chart_type === "pie") {
    const piePoints = points.filter((point) => point.value >= 0);
    const total = piePoints.reduce((sum, point) => sum + point.value, 0);
    if (piePoints.length < 2 || total <= 0) return null;
    const size = 240;
    const center = size / 2;
    const outerRadius = 92;
    const innerRadius = 56;
    let angle = -Math.PI / 2;
    const sectors = piePoints.flatMap((point, index) => {
      if (point.value <= 0) return [];
      const start = angle;
      const sweep = (point.value / total) * Math.PI * 2;
      angle += sweep;
      const end = angle;
      const large = sweep > Math.PI ? 1 : 0;
      const x1o = center + outerRadius * Math.cos(start);
      const y1o = center + outerRadius * Math.sin(start);
      const x2o = center + outerRadius * Math.cos(end);
      const y2o = center + outerRadius * Math.sin(end);
      const x2i = center + innerRadius * Math.cos(end);
      const y2i = center + innerRadius * Math.sin(end);
      const x1i = center + innerRadius * Math.cos(start);
      const y1i = center + innerRadius * Math.sin(start);
      const path = [
        `M ${x1o} ${y1o}`,
        `A ${outerRadius} ${outerRadius} 0 ${large} 1 ${x2o} ${y2o}`,
        `L ${x2i} ${y2i}`,
        `A ${innerRadius} ${innerRadius} 0 ${large} 0 ${x1i} ${y1i}`,
        "Z",
      ].join(" ");
      return [{ ...point, index, path, percent: (point.value / total) * 100 }];
    });
    const legendPoints = piePoints.map((point, index) => ({
      ...point,
      index,
      percent: total > 0 ? (point.value / total) * 100 : 0,
    }));

    return (
      <div className="cx-chart-pie-layout">
        <svg viewBox={`0 0 ${size} ${size}`} role="img" aria-labelledby={`${titleId} ${descId}`}>
          {svgTitle}{svgDescription}
          <circle cx={center} cy={center} r={outerRadius + 6} fill="#F5F9FA" />
          {sectors.map((sector) => (
            <path
              key={`${sector.label}-${sector.index}`}
              d={sector.path}
              fill={PALETTE[sector.index % PALETTE.length]}
              stroke="#FFFFFF"
              strokeWidth="2.5"
              strokeLinejoin="round"
            >
              <title>{`${sector.label}: ${numberFormat.format(sector.value)} (${numberFormat.format(sector.percent)}٪)`}</title>
            </path>
          ))}
          <text x={center} y={center - 2} textAnchor="middle" className="cx-donut-total">
            {numberFormat.format(total)}
          </text>
          <text x={center} y={center + 18} textAnchor="middle" className="cx-donut-label">
            الإجمالي
          </text>
        </svg>
        <ul className="cx-chart-legend" aria-label="مفتاح الرسم">
          {legendPoints.map((point) => (
            <li key={`${point.label}-${point.index}`}>
              <span
                className="cx-chart-swatch"
                style={{ backgroundColor: PALETTE[point.index % PALETTE.length] }}
                aria-hidden="true"
              />
              <span className="cx-chart-legend-name">{point.label}</span>
              <bdi>
                {numberFormat.format(point.value)}
                <small>{numberFormat.format(point.percent)}٪</small>
              </bdi>
            </li>
          ))}
        </ul>
      </div>
    );
  }

  return null;
}

export function AnalystInsights({ analysis, chart }: Props) {
  if (!analysis && !chart) return null;
  const allMetrics = Object.entries(analysis?.metrics ?? {})
    .sort(([left], [right]) => metricRank(left) - metricRank(right));
  const metrics = allMetrics.slice(0, 6);
  const outliers = analysis?.outliers ?? [];
  const renderableChart = hasRenderableChart(chart);
  if (!analysis && !renderableChart) return null;
  const chartElement = renderableChart && chart ? <ChartView chart={chart} /> : null;

  return (
    <section className="cx-analyst" aria-label="التحليل والرسم البياني" dir="rtl">
      <div className="cx-analyst-heading">
        <span className="cx-analyst-mark" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
            <path d="M4 19V11" />
            <path d="M10 19V5" />
            <path d="M16 19v-7" />
            <path d="M2 19h20" />
          </svg>
        </span>
        <div>
          <h3>تحليل النتائج</h3>
          <p>مؤشرات محسوبة من نتائج الاستعلام المفرج عنها</p>
        </div>
      </div>

      {chartElement && chart ? (
        <figure className="cx-chart-card">
          <div className="cx-chart-head">
            <figcaption className="cx-chart-title">{chart.title}</figcaption>
            <span className="cx-chart-badge">{CHART_TYPE_LABELS[chart.chart_type] ?? chart.chart_type}</span>
          </div>
          {chartElement}
        </figure>
      ) : analysis && (
        <p className="cx-chart-unavailable">لا تتوفر بيانات كافية أو مناسبة لإنشاء رسم بياني لهذه النتيجة.</p>
      )}

      {analysis?.summary && (
        <div className="cx-analyst-summary-card">
          <span className="cx-analyst-summary-label">الخلاصة</span>
          <p className="cx-analyst-summary">{analysis.summary}</p>
        </div>
      )}

      {analysis?.trend && !analysis.summary?.includes(analysis.trend) && (
        <div className="cx-analyst-trend">
          <span>الاتجاه</span>
          <p>{analysis.trend}</p>
        </div>
      )}

      {metrics.length > 0 && (
        <dl className="cx-metric-grid">
          {metrics.map(([key, value], index) => (
            <div className={`cx-metric${index === 0 ? " cx-metric-featured" : ""}`} key={key}>
              <dt>{metricLabel(key, analysis?.metric_labels)}</dt>
              <dd>{displayValue(value)}</dd>
            </div>
          ))}
        </dl>
      )}
      {metrics.length < allMetrics.length && (
        <p className="cx-analyst-note">تُعرض أهم 6 مؤشرات؛ راجع الجدول للتفاصيل الكاملة.</p>
      )}

      {outliers.length > 0 && (
        <details className="cx-outliers">
          <summary>القيم اللافتة <span>{outliers.length}</span></summary>
          <ul>
            {outliers.slice(0, 10).map((item, index) => (
              <li key={`${item.row_label}-${item.column}-${index}`}>
                <span>{item.row_label} · {item.column}</span>
                <bdi>{displayValue(item.value)}</bdi>
                {item.reason && <small>{item.reason}</small>}
              </li>
            ))}
          </ul>
          {outliers.length > 10 && <p>يُعرض أول 10 عناصر من أصل {outliers.length}.</p>}
        </details>
      )}
    </section>
  );
}
