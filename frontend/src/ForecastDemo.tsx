import { useEffect, useMemo, useState } from "react";
import { getForecastDemo, type ForecastDemo as ForecastDemoData } from "./api";

const stations = [
  ["7494", "Gaya · SFTI Kusdihra"],
  ["10599", "Patna · Rajbansi Nagar"],
  ["10823", "Muzaffarpur · MIT"],
];

export default function ForecastDemo() {
  const [station, setStation] = useState("7494");
  const [pollutant, setPollutant] = useState("PM10");
  const [data, setData] = useState<ForecastDemoData | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    getForecastDemo(station, pollutant)
      .then((result) => { if (!cancelled) { setData(result); setActiveIndex(0); setError(""); } })
      .catch((reason: unknown) => { if (!cancelled) setError(reason instanceof Error ? reason.message : "Demo replay unavailable"); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [station, pollutant]);

  const chart = useMemo(() => {
    if (!data?.points.length) return null;
    const values = data.points.map((point) => point.prediction_ug_m3);
    const maximum = Math.max(50, ...values) * 1.08;
    const path = values.map((value, index) => `${index ? "L" : "M"} ${36 + index * (688 / Math.max(values.length - 1, 1))} ${204 - (value / maximum) * 174}`).join(" ");
    return { path, maximum: Math.ceil(maximum) };
  }, [data]);

  return (
    <section className="forecast-demo-section" id="forecast">
      <div className="section-heading"><div><p className="eyebrow">MODEL DEMONSTRATION</p><h2>Archived 24-hour replay</h2><p>See how the research model estimated pollution levels for an earlier weather run. This is a demonstration, not today’s forecast.</p></div><span className="coming-soon">RESEARCH DEMO</span></div>
      <div className="forecast-demo-card">
        <div className="forecast-demo-controls">
          <label>Station<select value={station} onChange={(event) => setStation(event.target.value)}>{stations.map(([id, label]) => <option key={id} value={id}>{label} · {id}</option>)}</select></label>
          <label>Pollutant<select value={pollutant} onChange={(event) => setPollutant(event.target.value)}><option>PM10</option><option>PM2.5</option></select></label>
          {data && <span className="forecast-issue">Issue time: {new Date(data.issue_time_utc).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })} IST</span>}
        </div>
        {loading && <p className="forecast-message">Loading archived model replay…</p>}
        {error && <p className="forecast-message" role="alert">{error}. Install ML dependencies and ensure local model artifacts are present.</p>}
        {data && chart && !loading && <>
          <div className="forecast-chart-title"><strong>{data.station_name}</strong><span>{data.model} · {data.pm_source}</span></div>
          <div className="forecast-explainer"><span className="guide-spark" aria-hidden="true">i</span><p><strong>How to read this chart</strong> The line shows the model’s estimated level hour by hour after the archived run. Select a dot to inspect one estimate.</p></div>
          <div className="forecast-chart-wrap">
            <svg viewBox="0 0 760 242" role="img" aria-label={`${data.pollutant} archived 24-hour GRU forecast replay`}>
              {[0, 1, 2, 3].map((tick) => { const y = 204 - tick * 58; return <g key={tick}><line x1="36" x2="724" y1={y} y2={y} stroke="#e8ede7" /><text x="28" y={y + 4} textAnchor="end" fill="#849087" fontSize="10">{Math.round(chart.maximum * tick / 3)}</text></g>; })}
              <text x="8" y="116" transform="rotate(-90 8 116)" textAnchor="middle" fill="#849087" fontSize="10">{data.pollutant} (µg/m³)</text>
              <path d={chart.path} fill="none" stroke="#3d805d" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
              {data.points.map((point, index) => { const x = 36 + index * (688 / Math.max(data.points.length - 1, 1)); const y = 204 - (point.prediction_ug_m3 / chart.maximum) * 174; return <g key={point.lead_hour}><circle cx={x} cy={y} r="13" fill="transparent" className="forecast-hit-target" tabIndex={index === activeIndex ? 0 : -1} role="button" aria-label={`Hour ${point.lead_hour} estimate: ${point.prediction_ug_m3.toFixed(1)} micrograms per cubic metre`} onPointerEnter={() => setActiveIndex(index)} onFocus={() => setActiveIndex(index)} onClick={() => setActiveIndex(index)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); setActiveIndex(index); } }}><title>{`Lead ${point.lead_hour}: ${point.prediction_ug_m3} µg/m³`}</title></circle><circle cx={x} cy={y} r={activeIndex === index ? "5.5" : "3.4"} fill="#3d805d" className="forecast-value-point" pointerEvents="none" /></g>; })}
              {[0, 5, 11, 17, 23].map((index) => <text key={index} x={36 + index * (688 / 23)} y="230" textAnchor="middle" fill="#849087" fontSize="10">+{index + 1}h</text>)}
            </svg>
          </div>
          {data.points[activeIndex] && <div className="forecast-point-readout" aria-live="polite"><span className="readout-dot" /><div><small>Model estimate · +{data.points[activeIndex].lead_hour} hour</small><strong>{data.points[activeIndex].prediction_ug_m3.toFixed(1)} <small>µg/m³</small></strong></div><span>Estimated from archived inputs<br />Not a measured value</span></div>}
          <p className="chart-help">Select or hover over any dot to see its estimate. The hour labels show how far into the replay the estimate is.</p>
          <p className="forecast-disclaimer">{data.note} Forecast values are model estimates, not monitoring measurements or farm-level readings.</p>
        </>}
      </div>
    </section>
  );
}
