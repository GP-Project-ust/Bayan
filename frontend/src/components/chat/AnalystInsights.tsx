"use client";

import { useId } from "react";
import type { AnalysisPayload, ChartPayload } from "@/types";

type Props = {
  analysis?: AnalysisPayload | null;
  chart?: ChartPayload | null;
};

const COLORS = ["#087f8c", "#145a78", "#42a5a8", "#f0a44b", "#6d78b5", "#57a477", "#d26b62", "#8a6e9f"];
const numberFormat = new Intl.NumberFormat("ar", { maximumFractionDigits: 2 });

function metricLabel(key: string) {
  if (key === "row_count") return "عدد الصفوف";
  const [column, metric] = key.split(/\.(?=[^.]+$)/u);
  const labels: Record<string, string> = {
    count: "عدد القيم", sum: "المجموع", mean: "المتوسط", median: "الوسيط",
    min: "الحد الأدنى", max: "الحد الأعلى", stdev: "الانحراف المعياري",
    period_count: "عدد الفترات",
  };
  return metric && labels[metric] ? `${labels[metric]} · ${column}` : key;
}

function displayValue(value: number | string) {
  if (typeof value === "number") return Number.isFinite(value) ? numberFormat.format(value) : "—";
  return value;
}

function hasRenderableChart(chart: ChartPayload | null | undefined) {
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

function ChartView({ chart }: { chart: ChartPayload }) {
  const titleId = useId();
  const descId = useId();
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
  const svgDescription = <desc id={descId}>{`${chart.x_label || "الفئة"}، ${chart.y_label || chart.series_name || "القيمة"}`}</desc>;
  const axisColor = "#cbd5e1";
  const gridColor = "#e8eef3";
  if (chart.chart_type === "bar") {
    const width = 760;
    const left = 250;
    const right = 76;
    const top = 18;
    const rowHeight = 38;
    const bottom = 42;
    const height = top + points.length * rowHeight + bottom;
    const minValue = Math.min(0, ...points.map((point) => point.value));
    const maxValue = Math.max(0, ...points.map((point) => point.value));
    const range = maxValue - minValue || 1;
    const plotWidth = width - left - right;
    const zeroX = left + ((0 - minValue) / range) * plotWidth;
    return (
      <div className="cx-chart-frame">
        <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-labelledby={`${titleId} ${descId}`}>
          {svgTitle}{svgDescription}
          {[0, 0.25, 0.5, 0.75, 1].map((part) => {
            const x = left + part * plotWidth;
            const value = minValue + part * range;
            return <g key={part}>
              <line x1={x} y1={top - 4} x2={x} y2={height - bottom + 3} stroke={part === 0 ? axisColor : gridColor} />
              <text x={x} y={height - 12} textAnchor="middle" className="cx-chart-tick">{numberFormat.format(value)}</text>
            </g>;
          })}
          {points.map((point, index) => {
            const y = top + index * rowHeight + 7;
            const valueX = left + ((point.value - minValue) / range) * plotWidth;
            const barX = Math.min(zeroX, valueX);
            const barWidth = Math.max(1, Math.abs(valueX - zeroX));
            return <g key={`${point.label}-${index}`}>
              <text x={left - 12} y={y + 15} textAnchor="end" direction="rtl" unicodeBidi="plaintext" className="cx-chart-category">{point.label}</text>
              <rect x={barX} y={y} width={barWidth} height={22} rx={6} fill={COLORS[index % COLORS.length]}>
                <title>{`${point.label}: ${numberFormat.format(point.value)}`}</title>
              </rect>
              <text x={Math.min(width - 5, valueX + (point.value >= 0 ? 8 : -8))} y={y + 16} textAnchor={point.value >= 0 ? "start" : "end"} className="cx-chart-value">{numberFormat.format(point.value)}</text>
            </g>;
          })}
        </svg>
        <p className="cx-chart-axis">{chart.x_label || "الفئة"} · {chart.y_label || chart.series_name || "القيمة"}</p>
      </div>
    );
  }

  if (chart.chart_type === "line" || chart.chart_type === "scatter") {
    const width = 760;
    const height = 320;
    const left = 72;
    const right = 24;
    const top = 24;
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
    const minX = Math.min(...scatterPoints.map((point) => point.x));
    const maxX = Math.max(...scatterPoints.map((point) => point.x));
    const minY = Math.min(...scatterPoints.map((point) => point.value));
    const maxY = Math.max(...scatterPoints.map((point) => point.value));
    const xRange = maxX - minX || 1;
    const yRange = maxY - minY || 1;
    const coords = scatterPoints.map((point, index) => ({
      ...point,
      px: left + ((point.x - minX) / xRange) * plotWidth,
      py: top + plotHeight - ((point.value - minY) / yRange) * plotHeight,
      index,
    }));
    const visibleIndexes = new Set([0, coords.length - 1, ...Array.from({ length: 5 }, (_, index) => Math.round((index + 1) * (coords.length - 1) / 6))]);
    return (
      <div className="cx-chart-frame">
        <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-labelledby={`${titleId} ${descId}`}>
          {svgTitle}{svgDescription}
          {[0, 1, 2, 3, 4].map((part) => {
            const y = top + (part / 4) * plotHeight;
            const value = maxY - (part / 4) * (maxY - minY);
            return <g key={part}>
              <line x1={left} y1={y} x2={width - right} y2={y} stroke={gridColor} />
              <text x={left - 10} y={y + 4} textAnchor="end" className="cx-chart-tick">{numberFormat.format(value)}</text>
            </g>;
          })}
          <line x1={left} y1={top} x2={left} y2={top + plotHeight} stroke={axisColor} />
          <line x1={left} y1={top + plotHeight} x2={width - right} y2={top + plotHeight} stroke={axisColor} />
          {chart.chart_type === "line" && <polyline
            points={coords.map((point) => `${point.px},${point.py}`).join(" ")}
            fill="none" stroke={COLORS[0]} strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"
          />}
          {coords.map((point) => <circle key={`${point.label}-${point.index}`} cx={point.px} cy={point.py} r={chart.chart_type === "line" ? 4 : 5} fill={COLORS[0]} stroke="white" strokeWidth="2">
            <title>{`${point.label}: ${numberFormat.format(point.value)}`}</title>
          </circle>)}
          {chart.chart_type === "line" && coords.filter((point) => visibleIndexes.has(point.index)).map((point) => <text key={`label-${point.index}`} x={point.px} y={top + plotHeight + 22} textAnchor="middle" className="cx-chart-tick">{point.label}</text>)}
        </svg>
        <div className="cx-chart-axis-row"><span>{chart.x_label || (chart.chart_type === "line" ? "الفترة" : "المتغير الأول")}</span><span>{chart.y_label || chart.series_name || (chart.chart_type === "line" ? "القيمة" : "المتغير الثاني")}</span></div>
      </div>
    );
  }

  if (chart.chart_type === "pie") {
    const piePoints = points.filter((point) => point.value >= 0);
    const total = piePoints.reduce((sum, point) => sum + point.value, 0);
    if (piePoints.length < 2 || total <= 0) return null;
    const center = 112;
    const radius = 90;
    let angle = -Math.PI / 2;
    const sectors = piePoints.map((point, index) => {
      const start = angle;
      const sweep = (point.value / total) * Math.PI * 2;
      angle += sweep;
      const end = angle;
      const x1 = center + radius * Math.cos(start);
      const y1 = center + radius * Math.sin(start);
      const x2 = center + radius * Math.cos(end);
      const y2 = center + radius * Math.sin(end);
      const large = sweep > Math.PI ? 1 : 0;
      const path = `M ${center} ${center} L ${x1} ${y1} A ${radius} ${radius} 0 ${large} 1 ${x2} ${y2} Z`;
      return { ...point, index, path, percent: (point.value / total) * 100 };
    });
    return (
      <div className="cx-chart-pie-layout">
        <svg viewBox="0 0 224 224" role="img" aria-labelledby={`${titleId} ${descId}`}>
          {svgTitle}{svgDescription}
          {sectors.map((sector) => <path key={`${sector.label}-${sector.index}`} d={sector.path} fill={COLORS[sector.index % COLORS.length]} stroke="white" strokeWidth="2">
            <title>{`${sector.label}: ${numberFormat.format(sector.value)} (${numberFormat.format(sector.percent)}٪)`}</title>
          </path>)}
        </svg>
        <ul className="cx-chart-legend" aria-label="مفتاح الرسم">
          {sectors.map((sector) => <li key={`${sector.label}-${sector.index}`}>
            <span className="cx-chart-swatch" style={{ backgroundColor: COLORS[sector.index % COLORS.length] }} aria-hidden="true" />
            <span className="cx-chart-legend-name">{sector.label}</span>
            <bdi>{numberFormat.format(sector.value)} · {numberFormat.format(sector.percent)}٪</bdi>
          </li>)}
        </ul>
      </div>
    );
  }

  return null;
}

export function AnalystInsights({ analysis, chart }: Props) {
  if (!analysis && !chart) return null;
  const metrics = Object.entries(analysis?.metrics ?? {}).slice(0, 8);
  const outliers = analysis?.outliers ?? [];
  const renderableChart = hasRenderableChart(chart);
  if (!analysis && !renderableChart) return null;
  const chartElement = renderableChart && chart ? <ChartView chart={chart} /> : null;

  return (
    <section className="cx-analyst" aria-label="التحليل والرسم البياني" dir="rtl">
      {(renderableChart || analysis) && <div className="cx-analyst-heading">
        <span className="cx-analyst-mark" aria-hidden="true">↗</span>
        <div><h3>تحليل النتائج</h3><p>مؤشرات محسوبة من نتائج الاستعلام المفرج عنها</p></div>
      </div>}
      {chartElement && chart ? <figure className="cx-chart-card">
        <figcaption className="cx-chart-title">{chart.title}</figcaption>
        {chartElement}
      </figure> : analysis && <p className="cx-chart-unavailable">لا تتوفر بيانات كافية أو مناسبة لإنشاء رسم بياني لهذه النتيجة.</p>}
      {analysis?.summary && <p className="cx-analyst-summary">{analysis.summary}</p>}
      {analysis?.trend && !analysis.summary?.includes(analysis.trend) && <p className="cx-analyst-trend">الاتجاه: {analysis.trend}</p>}
      {metrics.length > 0 && <dl className="cx-metric-grid">
        {metrics.map(([key, value]) => <div className="cx-metric" key={key}>
          <dt>{metricLabel(key)}</dt><dd>{displayValue(value)}</dd>
        </div>)}
      </dl>}
      {metrics.length < Object.keys(analysis?.metrics ?? {}).length && <p className="cx-analyst-note">تُعرض أهم 8 مؤشرات؛ راجع الجدول للتفاصيل الكاملة.</p>}
      {outliers.length > 0 && <details className="cx-outliers">
        <summary>القيم اللافتة <span>{outliers.length}</span></summary>
        <ul>{outliers.slice(0, 10).map((item, index) => <li key={`${item.row_label}-${item.column}-${index}`}>
          <span>{item.row_label} · {item.column}</span><bdi>{displayValue(item.value)}</bdi>
          {item.reason && <small>{item.reason}</small>}
        </li>)}</ul>
        {outliers.length > 10 && <p>يُعرض أول 10 عناصر من أصل {outliers.length}.</p>}
      </details>}
    </section>
  );
}
