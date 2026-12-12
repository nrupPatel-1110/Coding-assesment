export type RiskLevel = 0 | 1 | 2 | 3 | 4;

export interface Place {
  label: string;
  lat: number;
  lon: number;
}

export interface TripInput {
  origin: Place | string;
  destination: Place | string;
  departure: string; // ISO-8601 with offset
  load_weight_lb: number;
  sample_interval_miles: 10 | 25 | 50;
}

export interface Checkpoint {
  index: number;
  mile: number;
  lat: number;
  lon: number;
  eta: string;
  wind_mph: number;
  gust_mph: number;
  rain_in_hr: number;
  snow_in_hr: number;
  level: RiskLevel;
  level_label: string;
  wind_level: RiskLevel;
  rain_level: RiskLevel;
  snow_level: RiskLevel;
  driver: "wind" | "rain" | "snow" | "none";
  covers_miles: number;
}

export interface RouteSegment {
  level: RiskLevel;
  path: [number, number][];
}

export interface Route {
  id: string;
  name: string;
  via: string;
  rank: number;
  recommended: boolean;
  reason: string;
  summary: string;
  distance_miles: number;
  duration_minutes: number;
  depart: string;
  eta: string;
  metrics: {
    miles_by_level: Record<"low" | "moderate" | "high" | "severe" | "no_travel", number>;
    avg_risk: number;
    max_level: RiskLevel;
    max_level_label: string;
  };
  segments: RouteSegment[];
  checkpoints: Checkpoint[];
}

export interface Analysis {
  origin: Place;
  destination: Place;
  departure: string;
  load_weight_lb: number;
  sample_interval_miles: number;
  recommended_route_id: string;
  recommendation_reason: string;
  routes: Route[];
  corridor_points: [number, number][];
}

export interface HeatPoint {
  lat: number;
  lon: number;
  score: number[];
  level: number[];
  wind: number[];
  rain: number[];
  snow: number[];
}

export interface HeatmapData {
  start: string;
  hours: number;
  points: HeatPoint[];
}
