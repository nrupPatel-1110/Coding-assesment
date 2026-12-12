import type { Analysis, HeatmapData, Place, TripInput } from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public details?: Record<string, string>,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, init);
  } catch (err) {
    if ((err as Error).name === "AbortError") throw err;
    throw new ApiError("Couldn't reach the server. Check your connection and try again.", 0);
  }
  const body = await res.json().catch(() => ({}));
  if (res.status === 429) throw new ApiError("Too many requests. Wait a moment and try again.", 429);
  if (!res.ok) throw new ApiError(body.error ?? `Request failed (${res.status})`, res.status, body.details);
  return body as T;
}

const json = (data: unknown, signal?: AbortSignal): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(data),
  signal,
});

export const searchPlaces = (q: string, signal?: AbortSignal) =>
  request<{ results: Place[] }>(`/api/geocode?q=${encodeURIComponent(q)}`, { signal }).then((r) => r.results);

export const analyzeTrip = (input: TripInput, signal?: AbortSignal) => request<Analysis>("/api/analyze", json(input, signal));

export const fetchHeatmap = (points: [number, number][], start: string, loadWeightLb: number, signal?: AbortSignal) =>
  request<HeatmapData>("/api/heatmap", json({ points, start, load_weight_lb: loadWeightLb }, signal));
