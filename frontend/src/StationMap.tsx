import { useEffect, useState } from "react";
import { CircleMarker, GeoJSON, MapContainer, Popup, TileLayer } from "react-leaflet";
import type { LatLngBoundsExpression, LatLngExpression } from "leaflet";
import type { GeoJsonObject } from "geojson";
import type { Station } from "./api";

type Props = { stations: Station[]; boundary: GeoJsonObject | null };

function isSelected(value: string | null): boolean {
  return ["yes", "true", "selected"].includes((value ?? "").trim().toLowerCase());
}

export default function StationMap({ stations, boundary }: Props) {
  const [activeStation, setActiveStation] = useState<Station | null>(null);
  const located = stations.filter((station) =>
    station.latitude !== null && station.longitude !== null &&
    Number.isFinite(station.latitude) && Number.isFinite(station.longitude),
  );
  useEffect(() => {
    if (activeStation && !stations.some((station) => station.station_id === activeStation.station_id)) setActiveStation(null);
  }, [activeStation, stations]);

  if (located.length === 0) {
    return <div className="map-empty">{stations.length ? "No coordinates are available for the current filters." : "Station coordinates will appear when inventory data is available."}</div>;
  }

  const positions = located.map((station) => [station.latitude!, station.longitude!] as [number, number]);
  const latitudes = positions.map(([latitude]) => latitude);
  const longitudes = positions.map(([, longitude]) => longitude);
  const south = Math.min(...latitudes);
  const north = Math.max(...latitudes);
  const west = Math.min(...longitudes);
  const east = Math.max(...longitudes);
  const padding = 0.25;
  const bounds: LatLngBoundsExpression = [
    [south - padding, west - padding],
    [north + padding, east + padding],
  ];
  const center = [(south + north) / 2, (west + east) / 2] as LatLngExpression;

  return <>
    <div className="station-map" role="region" aria-label="Map of station candidates">
      <MapContainer bounds={bounds} boundsOptions={{ padding: [28, 28], maxZoom: 9 }} center={center} zoom={7} scrollWheelZoom={false}>
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
          maxZoom={18}
        />
        {boundary && <GeoJSON data={boundary} style={{ color: "#557c4d", weight: 2.5, fillColor: "#82a875", fillOpacity: 0.08 }} />}
        {located.map((station) => {
          const selected = isSelected(station.selected_for_training);
          const active = activeStation?.station_id === station.station_id;
          const geographyColor = station.geography_status === "inside_bihar"
            ? { color: "#276247", fillColor: "#6f9b6b" }
            : station.geography_status === "outside_bihar"
              ? { color: "#a8483e", fillColor: "#e08072" }
              : { color: "#a67c35", fillColor: "#e2bd71" };
          return (
            <CircleMarker
              key={station.station_id}
              center={[station.latitude!, station.longitude!]}
              radius={active ? 10 : selected ? 8 : 6}
              pathOptions={{ ...geographyColor, weight: 1.5, fillOpacity: 0.9 }}
              eventHandlers={{ click: (event) => { setActiveStation(station); event.target.openPopup(); } }}
            >
              <Popup>
                <div className="map-popup">
                  <strong>{station.station_name}</strong>
                  <span>Candidate ID {station.station_id}{station.district ? ` · ${station.district}` : ""}</span>
                  <span>{station.available_pollutants.length ? station.available_pollutants.join(", ") : "Pollutants not reported"}</span>
                  <span>{selected ? "Selected for training" : "Candidate · not selected"}</span>
                  <span>{station.geography_status === "inside_bihar" ? "Inside Bihar boundary" : station.geography_status === "outside_bihar" ? `Outside Bihar${station.boundary_matched_state ? ` · ${station.boundary_matched_state}` : ""}` : "Boundary membership unknown"}</span>
                </div>
              </Popup>
            </CircleMarker>
          );
        })}
      </MapContainer>
    </div>
    {activeStation && <aside className="station-detail-card" aria-live="polite" aria-label="Selected station details">
      <div className="station-detail-mark" aria-hidden="true">⌖</div>
      <div className="station-detail-main"><span className="farm-card-kicker">SELECTED MONITORING STATION</span><strong>{activeStation.station_name}</strong><span>{activeStation.district ? `${activeStation.district} · ` : ""}Station ID {activeStation.station_id}</span></div>
      <div className="station-detail-facts"><span><small>Pollutants</small>{activeStation.available_pollutants.length ? activeStation.available_pollutants.map((item) => item === "PM25" ? "PM2.5" : item).join(", ") : "Not reported"}</span><span><small>Training review</small>{isSelected(activeStation.selected_for_training) ? "Selected" : "Candidate"}</span><span><small>Location check</small>{activeStation.geography_status === "inside_bihar" ? "Inside Bihar" : activeStation.geography_status === "outside_bihar" ? `Outside Bihar${activeStation.boundary_matched_state ? ` · ${activeStation.boundary_matched_state}` : ""}` : "Not verified"}</span></div>
      <button className="station-detail-close" type="button" aria-label="Close station details" onClick={() => setActiveStation(null)}>×</button>
    </aside>}
  </>;
}
