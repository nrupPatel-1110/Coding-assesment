import type { Place } from "./types";

export const MAX_LOAD_LB = 80_000;
export const MAX_DAYS_AHEAD = 12;
export const MAX_DAYS_BACK = 1;
export const MIN_TRIP_MILES = 1;

const DAY_MS = 86_400_000;
const COORDINATES = /^(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)$/;

export function normalizeText(value: string): string {
  return value.trim().toLocaleLowerCase().replace(/\s+/g, " ");
}

/** Reads "lat,lon" typed straight into a location box. */
export function parseCoordinates(value: string): Place | null {
  const match = value.trim().match(COORDINATES);
  if (!match) return null;
  const lat = Number(match[1]);
  const lon = Number(match[2]);
  if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
  return { label: `${lat.toFixed(4)}, ${lon.toFixed(4)}`, lat, lon };
}

export function milesBetween(a: Place, b: Place): number {
  const rad = (deg: number) => (deg * Math.PI) / 180;
  const dLat = rad(b.lat - a.lat);
  const dLon = rad(b.lon - a.lon);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLon / 2) ** 2;
  return 3958.7613 * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
}

export interface TripFields {
  origin: string;
  destination: string;
  departure: string; // value of a datetime-local input
  load: string;
}

/** Checks that need no network. Returns a message per invalid field. */
export function validateFields(fields: TripFields, now: Date = new Date()): Record<string, string> {
  const errors: Record<string, string> = {};
  if (fields.origin.trim().length < 2) errors.origin = "Enter a starting point.";
  if (fields.destination.trim().length < 2) errors.destination = "Enter a destination.";
  if (!errors.origin && !errors.destination && normalizeText(fields.origin) === normalizeText(fields.destination)) {
    errors.destination = `Choose a destination at least ${MIN_TRIP_MILES} mile from the origin.`;
  }

  const departure = new Date(fields.departure).getTime();
  if (!fields.departure || !Number.isFinite(departure)) errors.departure = "Choose a departure time.";
  else if (departure < now.getTime() - MAX_DAYS_BACK * DAY_MS) errors.departure = "Departure can't be more than a day in the past.";
  else if (departure > now.getTime() + MAX_DAYS_AHEAD * DAY_MS) errors.departure = `Choose a departure within ${MAX_DAYS_AHEAD} days.`;

  const load = Number(fields.load);
  if (fields.load.trim() === "" || !Number.isFinite(load) || load < 0 || load > MAX_LOAD_LB) {
    errors.load_weight_lb = `Enter a weight between 0 and ${MAX_LOAD_LB.toLocaleString()} lb.`;
  }
  return errors;
}
