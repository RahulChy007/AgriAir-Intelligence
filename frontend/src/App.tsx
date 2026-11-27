import { useEffect, useMemo, useState } from "react";
import { getBiharBoundary, getDataStatus, getStations, type DataStatus, type Station } from "./api";
import StationMap from "./StationMap";
import ObservationExplorer from "./ObservationExplorer";
import ForecastDemo from "./ForecastDemo";
import FarmInsights from "./FarmInsights";
import type { GeoJsonObject } from "geojson";

function displayDate(value: string | null): string {
  if (!value) return "Not audited";
  const parsed = new Date(value);
  return Number.isNaN(parsed.valueOf()) ? value : parsed.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

function isSelected(value: string | null): boolean {
  return ["yes", "true", "selected"].includes((value ?? "").trim().toLowerCase());
}

function App() {
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    try { return localStorage.getItem("agriair-theme") === "dark" ? "dark" : "light"; }
    catch { return "light"; }
  });
  const [stations, setStations] = useState<Station[]>([]);
  const [status, setStatus] = useState<DataStatus | null>(null);
  const [boundary, setBoundary] = useState<GeoJsonObject | null>(null);
  const [boundaryError, setBoundaryError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [pollutant, setPollutant] = useState("all");
  const [selectedOnly, setSelectedOnly] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([getStations(), getDataStatus()])
      .then(([stationRows, dataStatus]) => {
        if (cancelled) return;
        setStations(stationRows);
        setStatus(dataStatus);
        setError(null);
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(reason instanceof Error ? reason.message : "Could not connect to the AgriAir API.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    getBiharBoundary()
      .then((geojson) => { if (!cancelled) setBoundary(geojson); })
      .catch((reason: unknown) => {
        if (!cancelled) setBoundaryError(reason instanceof Error ? reason.message : "Bihar boundary is unavailable.");
      });
    return () => { cancelled = true; };
  }, []);

  const visibleStations = useMemo(() => {
    const query = search.trim().toLowerCase();
    return stations.filter((station) => {
      const matchesSearch = !query || `${station.station_name} ${station.district ?? ""} ${station.station_id}`.toLowerCase().includes(query);
      const matchesPollutant = pollutant === "all" || station.available_pollutants.some((item) => item.toLowerCase() === pollutant.toLowerCase());
      return matchesSearch && matchesPollutant && (!selectedOnly || isSelected(station.selected_for_training));
    });
  }, [pollutant, search, selectedOnly, stations]);

  const selectedCount = stations.filter((station) => isSelected(station.selected_for_training)).length;

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme === "dark" ? "#0e1712" : "#f5f7f2");
    try { localStorage.setItem("agriair-theme", theme); } catch { /* Theme still works for this visit. */ }
  }, [theme]);

  return (
    <main className="app-shell">
      <header className="topbar">
        <a className="brand" href="#top" aria-label="AgriAir home"><span className="brand-mark">A</span><span>Agri<span>Air</span></span></a>
        <nav aria-label="Main navigation"><a className="nav-active" href="#my-area">My area</a><a href="#stations">Nearby stations</a><a href="#observations">Past readings</a><a href="#forecast">Model demo</a></nav>
        <button className="theme-toggle" type="button" onClick={() => setTheme((current) => current === "light" ? "dark" : "light")} aria-label={`Switch to ${theme === "light" ? "dark" : "light"} mode`} aria-pressed={theme === "dark"}>
          <span className="theme-toggle-icon" aria-hidden="true">{theme === "light" ? "☾" : "☼"}</span>
          <span>{theme === "light" ? "Dark mode" : "Light mode"}</span>
        </button>
      </header>

      <section className="hero" id="top">
        <div className="hero-copy">
          <p className="eyebrow">AIR QUALITY · BIHAR</p>
          <h1>Know what’s in the air<br /><em>around your farm.</em></h1>
          <p className="hero-description">See readings from a nearby monitoring station, follow recent changes, and find a few practical checks for your field.</p>
          <a className="text-link" href="#my-area">Check my area <span aria-hidden="true">↘</span></a>
        </div>
        <div className="hero-art" aria-hidden="true">
          <div className="sun" /><div className="horizon horizon-back" /><div className="horizon horizon-front" />
          <div className="field-lines"><span /><span /><span /><span /></div>
          <div className="hero-caption"><span className="caption-dot" /> LOCAL MONITORING · FARMER FIELD NOTES</div>
        </div>
      </section>

      <section className="visitor-guide" aria-label="How to use AgriAir">
        <div className="visitor-guide-heading"><span className="guide-spark" aria-hidden="true">✳</span><div><p className="eyebrow">NEW HERE?</p><h2>A quick guide to this page</h2></div></div>
        <div className="visitor-guide-steps">
          <div><span>01</span><p><strong>Choose your area.</strong> Pick a nearby monitoring station or use your location to find the closest one listed.</p></div>
          <div><span>02</span><p><strong>Explore the dots.</strong> Hover, tap, or focus a chart point to see when it was recorded and what it measured.</p></div>
          <div><span>03</span><p><strong>Use it as context.</strong> These are station records and research estimates; they may not match conditions on your own plot.</p></div>
        </div>
      </section>

      <FarmInsights stations={stations} />

      <section className="status-strip" id="overview" aria-label="Project status">
        <div className="status-intro"><span className="section-kicker">LIVE PROJECT STATUS</span><span className="status-time">Local audited artifacts</span></div>
        <StatusMetric label="Station candidates" value={loading ? "—" : String(status?.inventory_station_count ?? stations.length)} detail="From inventory audit" />
        <StatusMetric label="Training selected" value={loading ? "—" : String(selectedCount)} detail="Requires validation" />
        <StatusMetric label="Inside / outside Bihar" value={loading ? "—" : `${status?.stations_inside_bihar ?? "—"} / ${status?.stations_outside_bihar ?? "—"}`} detail="GIS point-in-polygon audit" />
        <StatusMetric label="Forecast windows" value={loading ? "—" : status?.forecast_windows_available ? "Available" : "Pending"} detail="00Z archived runs" />
        <div className="status-metric forecast-state"><span className="metric-label">Forecast service</span><span className="state-pill"><i /> Not enabled</span><span className="metric-detail">No model registered</span></div>
      </section>

      <section className="map-section" aria-labelledby="map-title">
        <div className="section-heading map-heading">
          <div><p className="eyebrow">GEOGRAPHIC COVERAGE</p><h2 id="map-title">Candidate station locations</h2><p>Map points use the audited station coordinates and follow the inventory filters below.</p></div>
          <span className="map-legend"><i className="inside" /> Inside Bihar <i className="outside" /> Outside Bihar <i className="unknown" /> Unknown</span>
        </div>
        <StationMap stations={visibleStations} boundary={boundary} />
        {boundaryError && <p className="map-disclaimer">Boundary overlay unavailable: {boundaryError}</p>}
        <p className="map-disclaimer">Green outline: Bihar State Boundary layer from the state GIS portal. Marker color shows the audited coordinate’s point-in-polygon result. This does not verify station operation, data quality, or farm-level representativeness; OpenStreetMap is for orientation.</p>
      </section>

      <ObservationExplorer stations={stations} />

      <ForecastDemo />

      <section className="inventory-section" id="stations">
        <div className="section-heading">
          <div><p className="eyebrow">DATA COVERAGE</p><h2>Monitoring stations</h2><p>Candidate locations found in the source audit. Selection and data quality are still being reviewed.</p></div>
          <span className="record-count">{loading ? "Loading…" : `${visibleStations.length} records`}</span>
        </div>

        <div className="filters" role="search">
          <label className="search-box"><span aria-hidden="true">⌕</span><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search station or district" aria-label="Search station or district" /></label>
          <label className="select-wrap"><span className="sr-only">Filter by pollutant</span><select value={pollutant} onChange={(event) => setPollutant(event.target.value)}><option value="all">All pollutants</option><option value="PM25">PM2.5</option><option value="PM10">PM10</option></select></label>
          <label className="checkbox-filter"><input type="checkbox" checked={selectedOnly} onChange={(event) => setSelectedOnly(event.target.checked)} /> Selected for training</label>
        </div>

        {error && <div className="inline-alert" role="alert"><strong>Could not load project data.</strong><span>{error} Start the backend and refresh this page.</span></div>}
        {!error && !loading && visibleStations.length === 0 && <div className="empty-state">No station candidates match these filters.</div>}
        {!error && visibleStations.length > 0 && <div className="table-wrap"><table>
          <thead><tr><th>Station</th><th>District</th><th>Pollutants</th><th>Data period</th><th>Provider</th><th>Review status</th></tr></thead>
          <tbody>{visibleStations.map((station) => <tr key={station.station_id}>
            <td><div className="station-name">{station.station_name}</div><div className="station-id">ID {station.station_id}</div></td>
            <td>{station.district || "—"}</td>
            <td><div className="tag-list">{station.available_pollutants.length ? station.available_pollutants.map((item) => <span className="pollutant-tag" key={item}>{item === "PM25" ? "PM2.5" : item}</span>) : <span className="muted">Not reported</span>}</div></td>
            <td><span className="date-range">{displayDate(station.first_measurement)}<br />{displayDate(station.last_measurement)}</span></td>
            <td>{station.provider || "—"}</td>
            <td><span className={isSelected(station.selected_for_training) ? "review-pill approved" : "review-pill"}><i />{isSelected(station.selected_for_training) ? "Selected" : "Candidate"}</span></td>
          </tr>)}</tbody>
        </table></div>}
        <p className="table-note">Coordinates and provider metadata are available from the API. Candidate status does not imply validated coverage or suitability for model training.</p>
      </section>

      <footer><span className="brand footer-brand"><span className="brand-mark">A</span><span>Agri<span>Air</span></span></span><span>Built for transparent environmental research.</span><a href="http://127.0.0.1:8000/docs" target="_blank" rel="noreferrer">API documentation ↗</a></footer>
    </main>
  );
}

function StatusMetric({ label, value, detail }: { label: string; value: string; detail: string }) {
  return <div className="status-metric"><span className="metric-label">{label}</span><strong className="metric-value">{value}</strong><span className="metric-detail">{detail}</span></div>;
}

export default App;
