import type { GeoJsonObject } from "geojson";

export type Station = {
  station_id: string;
  station_name: string;
  district: string | null;
  latitude: number | null;
  longitude: number | null;
  provider: string | null;
  available_pollutants: string[];
  first_measurement: string | null;
  last_measurement: string | null;
  hourly_data_available: string | null;
  data_completeness: number | null;
  selected_for_training: string | null;
  geography_status: "inside_bihar" | "outside_bihar" | "unknown";
  boundary_matched_state: string | null;
  geography_checked_at: string | null;
};

export type DataStatus = {
  inventory_available: boolean;
  inventory_station_count: number | null;
  bihar_boundary_available: boolean;
  geographic_validation_available: boolean;
  stations_inside_bihar: number | null;
  stations_outside_bihar: number | null;
  stations_with_unknown_geography: number | null;
  forecast_windows_available: boolean;
  forecast_artifact_available: boolean;
  forecast_service_ready: boolean;
  note: string;
};

export type ObservationCandidate = {
  station_id: string;
  station_name: string;
  station_role: string;
  pollutant: string;
  timestamp_utc: string;
  period_end: string | null;
  timestamp_ist: string | null;
  value_ug_m3: number;
  source: string;
  source_station_id: string | null;
  source_unit: string | null;
  source_sample_count: number | null;
  source_coverage_percent: number | null;
  source_period_start: string | null;
  t2m: number | null;
  rh2m: number | null;
  ws10m: number | null;
  prectotcorr: number | null;
  t2m_time_coverage_fraction: number | null;
  rh2m_time_coverage_fraction: number | null;
  ws10m_time_coverage_fraction: number | null;
  prectotcorr_time_coverage_fraction: number | null;
  source_dataset: string;
};

export type ObservationCandidatePage = {
  total: number;
  limit: number;
  offset: number;
  note: string;
  items: ObservationCandidate[];
};

export type ForecastDemo = {
  mode: "archived_replay";
  model: string;
  station_id: string;
  station_name: string;
  pollutant: string;
  issue_time_utc: string;
  pm_source: string;
  source_consistent_window: boolean;
  note: string;
  points: { lead_hour: number; valid_time_utc: string; prediction_ug_m3: number }[];
};

export type FarmAdvisorRequest = {
  station_id: string;
  pollutant: "PM10" | "PM2.5";
  crop: "Rice" | "Wheat" | "Maize" | "Pulses" | "Vegetables" | "Other crop";
  crop_stage: "Early growth" | "Flowering" | "Grain or fruit development" | "Ripening" | "After harvest" | "Not sure";
  planned_activity: "General crop check" | "Spraying" | "Irrigation" | "Residue handling" | "Other";
  question: string;
  language: "English" | "Hindi";
};

export type FarmAdvisorResponse = {
  mode: "research_decision_support";
  summary: string;
  what_data_says: string;
  field_checks: { title: string; detail: string; source_ids: string[] }[];
  missing_info: string[];
  expert_follow_up: string;
  sources: { title: string; url: string; note: string }[];
  disclaimer: string;
};

export type FarmAdvisorStatus = {
  enabled: boolean;
  provider: string | null;
  model: string | null;
  data_mode: string;
};

const baseUrl = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`${baseUrl}${path}`);
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    throw new Error(detail?.detail ?? `API request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export const getStations = () => getJson<Station[]>("/api/v1/stations");
export const getDataStatus = () => getJson<DataStatus>("/api/v1/data/status");
export const getBiharBoundary = () => getJson<GeoJsonObject>("/api/v1/geography/bihar-boundary");
export const getForecastDemo = (stationId: string, pollutant: string) => {
  const params = new URLSearchParams({ station_id: stationId, pollutant });
  return getJson<ForecastDemo>(`/api/v1/forecasts/demo?${params.toString()}`);
};

export const getFarmAdvisorStatus = () => getJson<FarmAdvisorStatus>("/api/v1/advisor/status");

export async function requestFarmAdvice(input: FarmAdvisorRequest): Promise<FarmAdvisorResponse> {
  const response = await fetch(`${baseUrl}/api/v1/advisor/insights`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    throw new Error(detail?.detail ?? `AI adviser request failed (${response.status})`);
  }
  return response.json() as Promise<FarmAdvisorResponse>;
}

export async function getObservationCandidates(filters: {
  stationId: string;
  pollutant: string;
  from: string;
  to: string;
}): Promise<ObservationCandidatePage> {
  const params = new URLSearchParams({
    station_id: filters.stationId,
    pollutant: filters.pollutant,
    from: `${filters.from}T00:00:00Z`,
    to: `${filters.to}T23:59:59Z`,
    limit: "2000",
    offset: "0",
  });
  return getJson<ObservationCandidatePage>(`/api/v1/observation-candidates?${params.toString()}`);
}
