import { useEffect, useMemo, useState } from "react";
import { getObservationCandidates, type ObservationCandidate, type Station } from "./api";

function dateInputValue(date: Date): string {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 10);
}

function defaultRange(): { from: string; to: string } {
  const end = new Date();
  const start = new Date(end);
  start.setDate(start.getDate() - 30);
  return { from: dateInputValue(start), to: dateInputValue(end) };
}

function formatIst(value: string): string {
  return new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit", hour12: false,
  }).format(new Date(value));
}

function sourceColor(source: string): string {
  const palette = ["#357251", "#bc7542", "#566e9d", "#9b5c79"];
  const hash = [...source].reduce((total, character) => total + character.charCodeAt(0), 0);
  return palette[hash % palette.length];
}

function summarize(values: number[]) {
  const ordered = [...values].sort((left, right) => left - right);
  const middle = Math.floor(ordered.length / 2);
  return {
    count: ordered.length,
    mean: ordered.reduce((sum, value) => sum + value, 0) / ordered.length,
    median: ordered.length % 2 === 0 ? (ordered[middle - 1] + ordered[middle]) / 2 : ordered[middle],
    min: ordered[0],
    max: ordered[ordered.length - 1],
  };
}

function downloadCsv(rows: ObservationCandidate[], stationId: string, pollutant: string, from: string, to: string) {
  const columns: (keyof ObservationCandidate)[] = [
    "station_id", "station_name", "station_role", "pollutant", "timestamp_utc", "period_end", "timestamp_ist",
    "value_ug_m3", "source", "source_station_id", "source_unit", "source_sample_count", "source_coverage_percent",
    "source_period_start", "t2m", "rh2m", "ws10m", "prectotcorr", "t2m_time_coverage_fraction",
    "rh2m_time_coverage_fraction", "ws10m_time_coverage_fraction", "prectotcorr_time_coverage_fraction", "source_dataset",
  ];
  const escapeCell = (value: unknown) => `"${String(value ?? "").replaceAll('"', '""')}"`;
  const csv = [columns.map(escapeCell).join(","), ...rows.map((row) => columns.map((column) => escapeCell(row[column])).join(","))].join("\r\n");
  const blob = new Blob([`\uFEFF${csv}`], { type: "text/csv;charset=utf-8" });
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = `agriair-candidates-${stationId}-${pollutant.replaceAll(".", "")}-${from}-to-${to}.csv`;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

function ObservationChart({ rows, pollutant }: { rows: ObservationCandidate[]; pollutant: string }) {
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  useEffect(() => setActiveIndex(null), [rows, pollutant]);
  const chart = useMemo(() => {
    const points = rows.map((row) => ({ row, time: Date.parse(row.timestamp_utc) })).filter((point) => Number.isFinite(point.time));
    if (points.length === 0) return null;
    const minTime = Math.min(...points.map((point) => point.time));
    const maxTime = Math.max(...points.map((point) => point.time));
    const rawMin = Math.min(...points.map(({ row }) => row.value_ug_m3));
    const rawMax = Math.max(...points.map(({ row }) => row.value_ug_m3));
    const padding = Math.max((rawMax - rawMin) * 0.12, 2);
    const minValue = Math.max(0, rawMin - padding);
    const maxValue = rawMax + padding;
    const left = 56;
    const right = 850;
    const top = 18;
    const bottom = 218;
    const x = (time: number) => left + (maxTime === minTime ? 0.5 : (time - minTime) / (maxTime - minTime)) * (right - left);
    const y = (value: number) => bottom - (value - minValue) / (maxValue - minValue) * (bottom - top);
    const sources = [...new Set(points.map(({ row }) => row.source))].sort();
    return { points, minTime, maxTime, minValue, maxValue, left, right, top, bottom, x, y, sources };
  }, [rows]);

  if (!chart) return <div className="empty-state">No candidate observations match this station, pollutant, and date range.</div>;
  const selectedIndex = activeIndex !== null && activeIndex < chart.points.length ? activeIndex : 0;
  const active = chart.points[selectedIndex];
  const selectNearest = (clientX: number, clientY: number, rect: DOMRect) => {
    const x = (clientX - rect.left) / rect.width * 880;
    const y = (clientY - rect.top) / rect.height * 260;
    let closest = 0;
    let shortest = Number.POSITIVE_INFINITY;
    chart.points.forEach(({ row, time }, index) => {
      const distance = (chart.x(time) - x) ** 2 + (chart.y(row.value_ug_m3) - y) ** 2;
      if (distance < shortest) { shortest = distance; closest = index; }
    });
    setActiveIndex(closest);
  };
  const ticks = Array.from({ length: 5 }, (_, index) => chart.minValue + (chart.maxValue - chart.minValue) * index / 4);
  return <div className="observation-chart-wrap">
    <svg className="observation-chart" viewBox="0 0 880 260" preserveAspectRatio="none" role="group" tabIndex={0} aria-label={`${pollutant} readings chart. Use the left and right arrow keys to inspect readings.`}
      onPointerMove={(event) => selectNearest(event.clientX, event.clientY, event.currentTarget.getBoundingClientRect())}
      onPointerLeave={() => setActiveIndex(null)}
      onClick={(event) => selectNearest(event.clientX, event.clientY, event.currentTarget.getBoundingClientRect())}
      onKeyDown={(event) => {
        if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
        event.preventDefault();
        const next = selectedIndex + (event.key === "ArrowRight" ? 1 : -1);
        setActiveIndex(Math.max(0, Math.min(chart.points.length - 1, next)));
      }}>
      <rect x={chart.left} y={chart.top} width={chart.right - chart.left} height={chart.bottom - chart.top} fill="transparent" pointerEvents="all" />
      {ticks.map((tick) => <g key={tick}>
        <line x1={chart.left} x2={chart.right} y1={chart.y(tick)} y2={chart.y(tick)} className="chart-grid" />
        <text x={chart.left - 10} y={chart.y(tick) + 4} textAnchor="end" className="chart-tick">{tick.toFixed(0)}</text>
      </g>)}
      <line x1={chart.left} x2={chart.right} y1={chart.bottom} y2={chart.bottom} className="chart-axis" />
      <text x="15" y="120" transform="rotate(-90 15 120)" className="chart-axis-label">{pollutant} (µg/m³)</text>
      <text x={chart.left} y="242" className="chart-tick">{formatIst(new Date(chart.minTime).toISOString())}</text>
      <text x={chart.right} y="242" textAnchor="end" className="chart-tick">{formatIst(new Date(chart.maxTime).toISOString())}</text>
      {chart.points.map(({ row, time }, index) => <circle
        key={`${row.station_id}-${row.pollutant}-${row.timestamp_utc}-${row.source}-${index}`}
        cx={chart.x(time)} cy={chart.y(row.value_ug_m3)} r={selectedIndex === index ? "5.5" : "3.5"}
        fill={sourceColor(row.source)} className={`chart-point${selectedIndex === index ? " is-active" : ""}`} aria-hidden="true">
        <title>{`${formatIst(row.timestamp_utc)} · ${row.value_ug_m3.toFixed(2)} µg/m³ · ${row.source} · coverage ${row.source_coverage_percent === null ? "not reported" : `${row.source_coverage_percent}%`}`}</title>
      </circle>)}
    </svg>
    <div className="chart-point-readout" aria-live="polite"><span className="readout-dot" style={{ backgroundColor: sourceColor(active.row.source) }} /><div><small>Selected reading · {active.row.pollutant}</small><strong>{active.row.value_ug_m3.toFixed(1)} <small>µg/m³</small></strong></div><span>{formatIst(active.row.timestamp_utc)} IST<br />{active.row.source}<br />Coverage: {active.row.source_coverage_percent === null ? "not reported" : `${active.row.source_coverage_percent}%`}</span></div>
    <p className="chart-help">Each dot is one recorded station value. Move over a dot or select it to inspect the time, source, and reported coverage; gaps are not filled in.</p>
    <div className="chart-legend" aria-label="Data source legend">
      {chart.sources.map((source) => <span key={source}><i style={{ backgroundColor: sourceColor(source) }} />{source}</span>)}
    </div>
  </div>;
}

export default function ObservationExplorer({ stations }: { stations: Station[] }) {
  const [range, setRange] = useState(defaultRange);
  const [stationId, setStationId] = useState("");
  const [pollutant, setPollutant] = useState("PM10");
  const [rows, setRows] = useState<ObservationCandidate[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    if (stationId || stations.length === 0) return;
    const defaultStation = stations.find((station) => station.station_id === "7494") ?? stations[0];
    setStationId(defaultStation.station_id);
  }, [stationId, stations]);

  useEffect(() => {
    if (!stationId) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    getObservationCandidates({ stationId, pollutant, ...range })
      .then((page) => {
        if (cancelled) return;
        setRows(page.items);
        setTotal(page.total);
        setLoaded(true);
      })
      .catch((reason: unknown) => {
        if (cancelled) return;
        setError(reason instanceof Error ? reason.message : "Could not load observation candidates.");
        setRows([]);
        setTotal(0);
        setLoaded(false);
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [stationId, pollutant, range]);

  const station = stations.find((item) => item.station_id === stationId);
  const sourceSummaries = useMemo(() => {
    const grouped = new Map<string, { values: number[]; lowCoverage: number; coverageMissing: number }>();
    for (const row of rows) {
      const summary = grouped.get(row.source) ?? { values: [], lowCoverage: 0, coverageMissing: 0 };
      summary.values.push(row.value_ug_m3);
      if (row.source_coverage_percent === null) summary.coverageMissing += 1;
      else if (row.source_coverage_percent < 100) summary.lowCoverage += 1;
      grouped.set(row.source, summary);
    }
    return [...grouped.entries()].sort(([left], [right]) => left.localeCompare(right))
      .map(([source, summary]) => ({ source, ...summarize(summary.values), lowCoverage: summary.lowCoverage, coverageMissing: summary.coverageMissing }));
  }, [rows]);

  return <section className="observations-section" id="observations" aria-labelledby="observations-title">
    <div className="section-heading">
      <div><p className="eyebrow">HISTORICAL DATA · RESEARCH CANDIDATE</p><h2 id="observations-title">Explore air-quality observations</h2>
        <p>Source-tagged hourly records from the audited multi-year dataset. These are monitoring-station references, not farm measurements.</p></div>
      <span className="record-count">{loading ? "Loading…" : loaded ? `${total.toLocaleString("en-IN")} matching records` : "Database history"}</span>
    </div>
    <div className="observation-controls">
      <label><span>Station</span><select value={stationId} onChange={(event) => setStationId(event.target.value)}>
        {stations.map((item) => <option key={item.station_id} value={item.station_id}>{item.station_name} · {item.station_id}</option>)}
      </select></label>
      <label><span>Pollutant</span><select value={pollutant} onChange={(event) => setPollutant(event.target.value)}><option value="PM10">PM10</option><option value="PM2.5">PM2.5</option></select></label>
      <label><span>From</span><input type="date" value={range.from} max={range.to} onChange={(event) => setRange((value) => ({ ...value, from: event.target.value }))} /></label>
      <label><span>To</span><input type="date" value={range.to} min={range.from} onChange={(event) => setRange((value) => ({ ...value, to: event.target.value }))} /></label>
    </div>
    {error && <div className="inline-alert" role="alert"><strong>Could not load candidate history.</strong><span>{error} Confirm the API is running with the database configured.</span></div>}
    {!error && loading && <div className="observations-loading" role="status">Loading source-tagged observations…</div>}
    {!error && !loading && loaded && <>
      <div className="observation-chart-card">
        <div className="chart-summary"><div><strong>{station?.station_name ?? stationId}</strong><span>{pollutant} · {range.from} to {range.to}</span></div>
          <div className="chart-actions"><span>{rows.length.toLocaleString("en-IN")} shown</span><button type="button" className="download-button" disabled={rows.length === 0} onClick={() => downloadCsv(rows, stationId, pollutant, range.from, range.to)}>Download shown as CSV</button></div>
        </div>
        <ObservationChart rows={rows} pollutant={pollutant} />
        {total > rows.length && <p className="chart-cap-note">Showing the first {rows.length.toLocaleString("en-IN")} records in this range. Narrow the date range to inspect fewer records.</p>}
      </div>
      {sourceSummaries.length > 0 && <>
        <p className="source-summary-heading">Descriptive statistics for shown rows <span>µg/m³</span></p>
        <div className="source-summary-grid" aria-label="Descriptive statistics by source">
        {sourceSummaries.map((summary) => <article className="source-summary-card" key={summary.source}>
          <div className="source-summary-title"><i style={{ backgroundColor: sourceColor(summary.source) }} /><strong>{summary.source}</strong></div>
          <span className="source-records">{summary.count.toLocaleString("en-IN")} records shown</span>
          {(summary.lowCoverage > 0 || summary.coverageMissing > 0) && <span className="source-quality-note">{summary.lowCoverage.toLocaleString("en-IN")} below 100% coverage · {summary.coverageMissing.toLocaleString("en-IN")} unreported</span>}
          <dl><div><dt>Mean</dt><dd>{summary.mean.toFixed(1)}</dd></div><div><dt>Median</dt><dd>{summary.median.toFixed(1)}</dd></div><div><dt>Min</dt><dd>{summary.min.toFixed(1)}</dd></div><div><dt>Max</dt><dd>{summary.max.toFixed(1)}</dd></div></dl>
        </article>)}
        </div>
      </>}
      <p className="table-note">Dots show individual hourly candidate records; gaps are not interpolated. Hover a dot for its timestamp, value, and source. Values are shown in IST.</p>
      <p className="table-note">Statistics are descriptive for the rows currently shown and are grouped by source. The CSV contains those same rows; if the 2,000-row API cap applies, narrow the date range before exporting.</p>
    </>}
  </section>;
}
