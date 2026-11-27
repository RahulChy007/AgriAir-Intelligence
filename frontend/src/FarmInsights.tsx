import { useEffect, useMemo, useState, type FormEvent } from "react";
import { getFarmAdvisorStatus, getObservationCandidates, requestFarmAdvice, type FarmAdvisorResponse, type FarmAdvisorStatus, type ObservationCandidate, type Station } from "./api";

type Props = { stations: Station[] };

const DAY = 86_400_000;
const PERIOD_DAYS = 30;
const crops = ["Rice", "Wheat", "Maize", "Pulses", "Vegetables", "Other crop"];
const stages = ["Not sure", "Early growth", "Flowering", "Grain or fruit development", "Ripening", "After harvest"];
const activities = ["General crop check", "Spraying", "Irrigation", "Residue handling", "Other"];

function dateValue(value: Date) {
  return new Date(value.getTime() - value.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
}

function distanceKm(aLat: number, aLon: number, bLat: number, bLon: number) {
  const radians = (degrees: number) => degrees * Math.PI / 180;
  const dLat = radians(bLat - aLat);
  const dLon = radians(bLon - aLon);
  const term = Math.sin(dLat / 2) ** 2 + Math.cos(radians(aLat)) * Math.cos(radians(bLat)) * Math.sin(dLon / 2) ** 2;
  return 6371 * 2 * Math.atan2(Math.sqrt(term), Math.sqrt(1 - term));
}

function formatTime(value: string) {
  return new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: true }).format(new Date(value));
}

function FarmTrend({ rows, pollutant }: { rows: ObservationCandidate[]; pollutant: string }) {
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  useEffect(() => setActiveIndex(null), [rows, pollutant]);
  const trend = useMemo(() => {
    if (!rows.length) return null;
    const newest = Math.max(...rows.map((row) => Date.parse(row.timestamp_utc)));
    const source = rows.filter((row) => Date.parse(row.timestamp_utc) === newest).sort((a, b) => b.value_ug_m3 - a.value_ug_m3)[0].source;
    const sourceRows = rows.filter((row) => row.source === source)
      .sort((a, b) => Date.parse(a.timestamp_utc) - Date.parse(b.timestamp_utc));
    const unique = [...new Map(sourceRows.map((row) => [row.timestamp_utc, row])).values()];
    const values = unique.map((row) => row.value_ug_m3);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const range = Math.max(max - min, 1);
    const chartPoints = unique.map((row, index) => ({ row, x: index / Math.max(values.length - 1, 1) * 660 + 50, y: 145 - (row.value_ug_m3 - min) / range * 105 }));
    const points = chartPoints.map(({ x, y }, index) => `${index ? "L" : "M"} ${x.toFixed(1)} ${y.toFixed(1)}`).join(" ");
    const latest = [...unique].reverse().find((row) => row.timestamp_utc === new Date(newest).toISOString()) ?? unique.at(-1)!;
    const firstRecent = unique.find((row) => Date.parse(row.timestamp_utc) >= newest - DAY);
    const lastRecent = unique.filter((row) => Date.parse(row.timestamp_utc) >= newest - DAY).at(-1);
    let direction = "Not enough recent readings to compare";
    if (firstRecent && lastRecent && firstRecent !== lastRecent) {
      const delta = lastRecent.value_ug_m3 - firstRecent.value_ug_m3;
      direction = Math.abs(delta) < Math.max(lastRecent.value_ug_m3 * 0.05, 1)
        ? "Little change over the latest day"
        : delta > 0 ? "Higher over the latest day" : "Lower over the latest day";
    }
    return { latest, source, points, chartPoints, min, max, direction, count: unique.length, pollutant };
  }, [pollutant, rows]);

  if (!trend) return <div className="farm-empty"><span className="farm-empty-icon">⌁</span><strong>No recent station readings found</strong><span>Try another nearby station or check again later. This area’s data may be incomplete.</span></div>;
  return <>
    <div className="farm-reading">
      <div><span className="farm-reading-label">Latest station reading · {trend.pollutant}</span><strong>{trend.latest.value_ug_m3.toFixed(1)} <small>µg/m³</small></strong></div>
      <span className="farm-reading-time">{formatTime(trend.latest.timestamp_utc)} IST<br />{trend.source}</span>
    </div>
    <div className="farm-chart-wrap">
      <svg className="farm-chart" viewBox="0 0 720 180" preserveAspectRatio="none" role="group" tabIndex={0} aria-label={`${trend.pollutant} station history chart. Use the left and right arrow keys to inspect readings.`}
        onPointerMove={(event) => {
          const rect = event.currentTarget.getBoundingClientRect();
          const x = (event.clientX - rect.left) / rect.width * 720;
          const y = (event.clientY - rect.top) / rect.height * 180;
          let closest = 0;
          let shortest = Number.POSITIVE_INFINITY;
          trend.chartPoints.forEach((point, index) => {
            const distance = (point.x - x) ** 2 + (point.y - y) ** 2;
            if (distance < shortest) { shortest = distance; closest = index; }
          });
          setActiveIndex(closest);
        }}
        onPointerLeave={() => setActiveIndex(null)}
        onClick={(event) => {
          const rect = event.currentTarget.getBoundingClientRect();
          const x = (event.clientX - rect.left) / rect.width * 720;
          const y = (event.clientY - rect.top) / rect.height * 180;
          let closest = 0;
          let shortest = Number.POSITIVE_INFINITY;
          trend.chartPoints.forEach((point, index) => {
            const distance = (point.x - x) ** 2 + (point.y - y) ** 2;
            if (distance < shortest) { shortest = distance; closest = index; }
          });
          setActiveIndex(closest);
        }}
        onKeyDown={(event) => {
          if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
          event.preventDefault();
          const current = activeIndex ?? trend.chartPoints.length - 1;
          setActiveIndex(Math.max(0, Math.min(trend.chartPoints.length - 1, current + (event.key === "ArrowRight" ? 1 : -1))));
        }}>
        <rect x="0" y="0" width="720" height="180" fill="transparent" pointerEvents="all" />
        <line x1="45" x2="710" y1="40" y2="40" /><line x1="45" x2="710" y1="92" y2="92" /><line x1="45" x2="710" y1="145" y2="145" />
        <text x="38" y="44" textAnchor="end" className="farm-chart-tick">{trend.max.toFixed(0)}</text><text x="38" y="96" textAnchor="end" className="farm-chart-tick">{((trend.max + trend.min) / 2).toFixed(0)}</text><text x="38" y="149" textAnchor="end" className="farm-chart-tick">{trend.min.toFixed(0)}</text>
        <path d={trend.points} />
        {trend.chartPoints.map(({ row, x, y }, index) => <circle key={`${row.timestamp_utc}-${index}`} cx={x} cy={y} r={activeIndex === index ? 4.5 : 2.5} className="farm-chart-point" aria-hidden="true" />)}
        {activeIndex !== null && trend.chartPoints[activeIndex] && <g className="farm-chart-active-point" pointerEvents="none"><line x1={trend.chartPoints[activeIndex].x} x2={trend.chartPoints[activeIndex].x} y1="20" y2="155" /><circle cx={trend.chartPoints[activeIndex].x} cy={trend.chartPoints[activeIndex].y} r="8" /></g>}
      </svg>
      <div className="farm-chart-labels"><span>30 days ago</span><span>Most recent records</span></div>
    </div>
    {trend.chartPoints[activeIndex ?? trend.chartPoints.length - 1] && <div className="farm-point-readout" aria-live="polite"><span>Selected station reading</span><strong>{trend.chartPoints[activeIndex ?? trend.chartPoints.length - 1].row.value_ug_m3.toFixed(1)} µg/m³</strong><small>{formatTime(trend.chartPoints[activeIndex ?? trend.chartPoints.length - 1].row.timestamp_utc)} IST</small></div>}
    <p className="chart-help">Each dot is a recorded value from this nearby monitor. Select a dot to inspect it; missing hours are not estimated.</p>
    <div className="farm-reading-footer"><span className="trend-dot" />{trend.direction}<span>{trend.count.toLocaleString("en-IN")} readings shown · {trend.min.toFixed(1)}–{trend.max.toFixed(1)} µg/m³</span></div>
  </>;
}

export default function FarmInsights({ stations }: Props) {
  const usable = useMemo(() => stations.filter((station) => station.geography_status === "inside_bihar" && station.latitude !== null && station.longitude !== null), [stations]);
  const [stationId, setStationId] = useState("");
  const [pollutant, setPollutant] = useState("PM2.5");
  const [crop, setCrop] = useState("Rice");
  const [rows, setRows] = useState<ObservationCandidate[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const [locationNote, setLocationNote] = useState("");
  const [distance, setDistance] = useState<number | null>(null);
  const [cropStage, setCropStage] = useState("Not sure");
  const [activity, setActivity] = useState("General crop check");
  const [question, setQuestion] = useState("");
  const [language, setLanguage] = useState<"English" | "Hindi">("English");
  const [advisorStatus, setAdvisorStatus] = useState<FarmAdvisorStatus | null>(null);
  const [advice, setAdvice] = useState<FarmAdvisorResponse | null>(null);
  const [adviceError, setAdviceError] = useState("");
  const [adviceLoading, setAdviceLoading] = useState(false);

  useEffect(() => {
    if (!stationId && usable.length) setStationId((usable.find((station) => station.station_id === "7494") ?? usable[0]).station_id);
  }, [stationId, usable]);

  useEffect(() => {
    if (!stationId) return;
    let cancelled = false;
    const end = new Date();
    const start = new Date(end.getTime() - PERIOD_DAYS * DAY);
    setLoading(true);
    setError("");
    getObservationCandidates({ stationId, pollutant, from: dateValue(start), to: dateValue(end) })
      .then((page) => { if (!cancelled) setRows(page.items); })
      .catch((reason: unknown) => { if (!cancelled) { setRows([]); setError(reason instanceof Error ? reason.message : "Could not load nearby station data."); } })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [reloadKey, stationId, pollutant]);

  useEffect(() => {
    getFarmAdvisorStatus().then(setAdvisorStatus).catch(() => setAdvisorStatus(null));
  }, []);

  const station = stations.find((item) => item.station_id === stationId);

  function useMyLocation() {
    if (!navigator.geolocation) { setLocationNote("Location is not available in this browser. Choose a station from the list instead."); return; }
    setLocationNote("Finding the closest station…");
    navigator.geolocation.getCurrentPosition(({ coords }) => {
      const nearest = usable.reduce<{ station: Station; km: number } | null>((best, item) => {
        const km = distanceKm(coords.latitude, coords.longitude, item.latitude!, item.longitude!);
        return !best || km < best.km ? { station: item, km } : best;
      }, null);
      if (!nearest) { setLocationNote("Station locations are not available yet."); return; }
      setStationId(nearest.station.station_id);
      setDistance(nearest.km);
      setLocationNote(`Showing the closest listed monitor, about ${nearest.km.toFixed(1)} km away.`);
    }, () => setLocationNote("Could not read your location. Check browser permission or choose a station from the list."), { enableHighAccuracy: false, timeout: 10000, maximumAge: 300000 });
  }

  async function askAdvisor(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!stationId || !advisorStatus?.enabled) return;
    setAdviceLoading(true);
    setAdviceError("");
    setAdvice(null);
    try {
      const result = await requestFarmAdvice({
        station_id: stationId,
        pollutant: pollutant as "PM10" | "PM2.5",
        crop: crop as "Rice" | "Wheat" | "Maize" | "Pulses" | "Vegetables" | "Other crop",
        crop_stage: cropStage as "Early growth" | "Flowering" | "Grain or fruit development" | "Ripening" | "After harvest" | "Not sure",
        planned_activity: activity as "General crop check" | "Spraying" | "Irrigation" | "Residue handling" | "Other",
        question: question.trim(),
        language,
      });
      setAdvice(result);
    } catch (reason) {
      setAdviceError(reason instanceof Error ? reason.message : "Could not prepare a field note. Please try again.");
    } finally {
      setAdviceLoading(false);
    }
  }

  return <section className="farm-workspace" id="my-area" aria-labelledby="farm-title">
    <div className="farm-workspace-heading">
      <div><p className="eyebrow">YOUR AREA · FIELD NOTES</p><h2 id="farm-title">Air around your farm</h2><p>Choose a nearby monitor to see what it has recorded. Readings can differ from conditions on your land.</p></div>
      <span className="area-chip"><i /> Station data · not a farm sensor</span>
    </div>
    <div className="farm-grid">
      <article className="farm-card farm-air-card">
        <div className="farm-card-top"><div><span className="farm-card-kicker">NEARBY MONITOR</span><h3>{station?.station_name ?? "Choose a station"}</h3><p>{station?.district ? `${station.district} · Bihar` : "Bihar"}{distance !== null ? ` · ${distance.toFixed(1)} km from your location` : ""}</p></div><span className="monitor-symbol" aria-hidden="true">◉</span></div>
        <div className="farm-controls">
          <label className="farm-select-label"><span>Area / station</span><select value={stationId} onChange={(event) => { setStationId(event.target.value); setDistance(null); setLocationNote(""); }} aria-label="Choose an area or nearby monitoring station">
            {usable.map((item) => <option key={item.station_id} value={item.station_id}>{item.district ? `${item.district} · ${item.station_name}` : item.station_name} · ${item.station_id}</option>)}
          </select></label>
          <button className="location-button" type="button" onClick={useMyLocation}><span aria-hidden="true">◎</span> Use my location</button>
        </div>
        {locationNote && <p className="location-note" role="status">{locationNote}</p>}
        <div className="farm-pollutant-tabs" role="group" aria-label="Choose pollutant">
          {[["PM2.5", "Fine particles"], ["PM10", "Coarse particles"]].map(([value, label]) => <button key={value} type="button" aria-pressed={pollutant === value} onClick={() => setPollutant(value)}>{value}<small>{label}</small></button>)}
        </div>
        <div className="farm-data-panel" aria-live="polite">
          {loading ? <div className="farm-loading"><span /> Checking the latest records…</div> : error ? <div className="farm-data-error"><strong>Couldn’t reach the station history.</strong><span>{error} Check that the site and data service are running, or try again.</span><button type="button" onClick={() => setReloadKey((value) => value + 1)}>Try again</button></div> : <FarmTrend rows={rows} pollutant={pollutant} />}
        </div>
        <p className="farm-source-note">Source-tagged candidate readings from the selected monitor. The latest record may not be current; timestamps are shown in India time.</p>
      </article>
      <article className="farm-card farm-field-card">
        <div className="farm-card-top"><div><span className="farm-card-kicker">PRACTICAL FIELD CHECKLIST</span><h3>What to keep in mind</h3><p>Use local observations and trusted advice for decisions on your plot.</p></div><span className="field-symbol" aria-hidden="true">✳</span></div>
        <label className="farm-select-label crop-select-label"><span>What are you growing?</span><select value={crop} onChange={(event) => setCrop(event.target.value)}>{crops.map((item) => <option key={item}>{item}</option>)}</select></label>
        <div className="field-checklist" key={crop}>
          <div className="field-note"><span>01</span><p><strong>Check the crop itself.</strong> Look for changes in leaves, flowers, or growth. A nearby monitor cannot tell us what is happening in your field.</p></div>
          <div className="field-note"><span>02</span><p><strong>Before spraying, check wind and the product label.</strong> The station reading does not measure conditions on your plot.</p></div>
          <div className="field-note"><span>03</span><p><strong>Keep residue out of the fire.</strong> Ask your local Krishi Vigyan Kendra about residue management options for {crop.toLowerCase()} fields.</p></div>
        </div>
        <a className="field-resource-link" href="https://icar.gov.in/en/kharif-agro-advisory-farmers" target="_blank" rel="noreferrer">Find seasonal advice from ICAR <span aria-hidden="true">↗</span></a>
      </article>
      <article className="farm-card ai-advisor-card">
        <div className="farm-card-top"><div><span className="farm-card-kicker">OPTIONAL AI RESEARCH HELPER</span><h3>Ask about these readings</h3><p>Get a plain-language explanation of this station history and any archived replay available for it.</p></div><span className="ai-symbol" aria-hidden="true">✳</span></div>
        <form className="advisor-form" onSubmit={askAdvisor}>
          <label className="farm-select-label"><span>Growth stage</span><select value={cropStage} onChange={(event) => setCropStage(event.target.value)}>{stages.map((item) => <option key={item}>{item}</option>)}</select></label>
          <label className="farm-select-label"><span>What are you planning?</span><select value={activity} onChange={(event) => setActivity(event.target.value)}>{activities.map((item) => <option key={item}>{item}</option>)}</select></label>
          <label className="farm-select-label advisor-question"><span>Ask a question (optional)</span><textarea maxLength={600} rows={3} value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="For example: What should I check before spraying?" /></label>
          <div className="advisor-submit-row">
            <label className="farm-select-label advisor-language"><span>Reply in</span><select value={language} onChange={(event) => setLanguage(event.target.value as "English" | "Hindi")}><option>English</option><option>Hindi</option></select></label>
            <button className="advisor-button" type="submit" disabled={!advisorStatus?.enabled || adviceLoading || !stationId}>{adviceLoading ? <><span className="advisor-spinner" /> Preparing your field note…</> : "Prepare my field note"}<span aria-hidden="true">↗</span></button>
          </div>
        </form>
        {!advisorStatus?.enabled && <p className="advisor-setup-note" role="status">AI is not connected yet. The project owner needs to add the AI provider key to the backend environment and restart the API.</p>}
        <p className="advisor-privacy-note">When you request a note, the selected station history, crop details, and your question go to the configured AI provider. Your device coordinates are not sent.</p>
        {adviceLoading && <div className="advisor-loading" role="status"><span className="advisor-spinner" /> Looking at the selected data…</div>}
        {adviceError && <div className="advisor-error" role="alert">{adviceError}</div>}
        {advice && <section className="advisor-result" aria-live="polite" aria-label="AI field note">
          <div className="advisor-result-heading"><span className="farm-card-kicker">YOUR FIELD NOTE</span><span className="research-badge">RESEARCH AID</span></div>
          <p className="advisor-summary">{advice.summary}</p>
          <div className="advisor-evidence"><strong>What the records show</strong><p>{advice.what_data_says}</p></div>
          {advice.field_checks.length > 0 && <div className="advisor-checks">{advice.field_checks.map((check, index) => <div className="advisor-check" key={`${check.title}-${index}`}><span>{String(index + 1).padStart(2, "0")}</span><p><strong>{check.title}</strong>{check.detail}</p></div>)}</div>}
          {advice.missing_info.length > 0 && <div className="advisor-missing"><strong>What we still don’t know</strong><ul>{advice.missing_info.map((item, index) => <li key={index}>{item}</li>)}</ul></div>}
          <div className="advisor-expert"><strong>For a crop-specific decision</strong><p>{advice.expert_follow_up}</p></div>
          {advice.sources.length > 0 && <div className="advisor-sources"><strong>Sources</strong>{advice.sources.map((source) => <a key={source.url} href={source.url} target="_blank" rel="noreferrer">{source.title} ↗</a>)}</div>}
          <p className="advisor-disclaimer">{advice.disclaimer}</p>
        </section>}
      </article>
    </div>
    <p className="farm-caution"><strong>A note about these insights:</strong> This page shows historical candidate measurements from a monitoring station, not a live reading at your farm. The crop checklist is general information, not an air-quality alert, diagnosis, or crop-specific recommendation. For local decisions, contact your KVK or agriculture officer.</p>
  </section>;
}
