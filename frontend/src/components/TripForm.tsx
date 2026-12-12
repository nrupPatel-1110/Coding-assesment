import { useEffect, useRef, useState } from "react";
import { searchPlaces } from "../api";
import { defaultDeparture, localInputToIso, toLocalInputValue } from "../format";
import type { Place, TripInput } from "../types";
import { MAX_DAYS_AHEAD, MAX_DAYS_BACK, MAX_LOAD_LB, MIN_TRIP_MILES, milesBetween, parseCoordinates, validateFields } from "../tripValidation";
import { PlaceInput } from "./PlaceInput";

interface Props {
  busy: boolean;
  serverErrors?: Record<string, string>;
  onSubmit: (input: TripInput) => void;
  onValidationError?: () => void;
  onInputChange?: () => void;
}

const INTERVALS = [10, 25, 50] as const;
const DAY_MS = 86_400_000;

const EXAMPLE_ORIGIN: Place = { label: "Chicago, Illinois", lat: 41.8781, lon: -87.6298 };
const EXAMPLE_DESTINATION: Place = { label: "Denver, Colorado", lat: 39.7392, lon: -104.9903 };

/** A location the driver picked from the list, typed as coordinates, or typed as a name we look up. */
async function resolveLocation(text: string, picked: Place | null, signal: AbortSignal): Promise<Place> {
  if (picked) return picked;
  const coordinates = parseCoordinates(text);
  if (coordinates) return coordinates;
  const [best] = await searchPlaces(text.trim(), signal);
  if (!best) throw new Error(`Couldn't find "${text.trim()}". Try a nearby city or enter coordinates as lat,lon.`);
  return best;
}

export function TripForm({ busy, serverErrors, onSubmit, onValidationError, onInputChange }: Props) {
  const [origin, setOrigin] = useState("");
  const [originPlace, setOriginPlace] = useState<Place | null>(null);
  const [destination, setDestination] = useState("");
  const [destPlace, setDestPlace] = useState<Place | null>(null);
  const [departure, setDeparture] = useState(defaultDeparture);
  const [load, setLoad] = useState("42000");
  const [interval, setInterval] = useState<(typeof INTERVALS)[number]>(25);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [resolving, setResolving] = useState(false);
  const lookup = useRef<AbortController | null>(null);

  useEffect(() => () => lookup.current?.abort(), []);

  const shown = { ...serverErrors, ...errors };
  const disabled = busy || resolving;
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;

  const clearError = (field: string) => {
    setErrors((current) => {
      if (!(field in current)) return current;
      const next = { ...current };
      delete next[field];
      return next;
    });
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const problems = validateFields({ origin, destination, departure, load });
    if (Object.keys(problems).length) {
      setErrors(problems);
      onValidationError?.();
      return;
    }

    lookup.current?.abort();
    const controller = new AbortController();
    lookup.current = controller;
    setErrors({});
    setResolving(true);

    const [from, to] = await Promise.allSettled([
      resolveLocation(origin, originPlace, controller.signal),
      resolveLocation(destination, destPlace, controller.signal),
    ]);
    if (controller.signal.aborted) return;
    setResolving(false);

    const lookupErrors: Record<string, string> = {};
    if (from.status === "rejected") lookupErrors.origin = (from.reason as Error).message;
    if (to.status === "rejected") lookupErrors.destination = (to.reason as Error).message;
    if (from.status === "fulfilled" && to.status === "fulfilled" && milesBetween(from.value, to.value) < MIN_TRIP_MILES) {
      lookupErrors.destination = `Choose a destination at least ${MIN_TRIP_MILES} mile from the origin.`;
    }
    if (Object.keys(lookupErrors).length || from.status !== "fulfilled" || to.status !== "fulfilled") {
      setErrors(lookupErrors);
      onValidationError?.();
      return;
    }

    // Show what the typed text turned into, so a wrong match is easy to spot.
    setOrigin(from.value.label);
    setOriginPlace(from.value);
    setDestination(to.value.label);
    setDestPlace(to.value);

    onSubmit({
      origin: from.value,
      destination: to.value,
      departure: localInputToIso(departure),
      load_weight_lb: Number(load),
      sample_interval_miles: interval,
    });
  };

  const useExample = () => {
    onInputChange?.();
    setOrigin(EXAMPLE_ORIGIN.label);
    setOriginPlace(EXAMPLE_ORIGIN);
    setDestination(EXAMPLE_DESTINATION.label);
    setDestPlace(EXAMPLE_DESTINATION);
    setErrors({});
  };

  const now = new Date();

  return (
    <form className="trip-form" onSubmit={submit} noValidate>
      <PlaceInput
        label="Origin"
        value={origin}
        placeholder="City, address or lat,lon"
        disabled={disabled}
        error={shown.origin}
        onTextChange={(t) => {
          onInputChange?.();
          clearError("origin");
          setOrigin(t);
          setOriginPlace(null);
        }}
        onSelect={(p) => {
          onInputChange?.();
          clearError("origin");
          setOrigin(p.label);
          setOriginPlace(p);
        }}
      />
      <PlaceInput
        label="Destination"
        value={destination}
        placeholder="City, address or lat,lon"
        disabled={disabled}
        error={shown.destination}
        onTextChange={(t) => {
          onInputChange?.();
          clearError("destination");
          setDestination(t);
          setDestPlace(null);
        }}
        onSelect={(p) => {
          onInputChange?.();
          clearError("destination");
          setDestination(p.label);
          setDestPlace(p);
        }}
      />

      <div className="row">
        <div className="field">
          <label htmlFor="departure">Departure</label>
          <input
            id="departure"
            type="datetime-local"
            disabled={disabled}
            value={departure}
            min={toLocalInputValue(new Date(now.getTime() - MAX_DAYS_BACK * DAY_MS))}
            max={toLocalInputValue(new Date(now.getTime() + MAX_DAYS_AHEAD * DAY_MS))}
            onChange={(e) => {
              onInputChange?.();
              clearError("departure");
              setDeparture(e.target.value);
            }}
            aria-invalid={Boolean(shown.departure)}
            aria-describedby="departure-zone"
          />
          {shown.departure && <p className="field-error">{shown.departure}</p>}
        </div>
        <div className="field">
          <label htmlFor="load">Load weight (lb)</label>
          <input
            id="load"
            type="number"
            disabled={disabled}
            inputMode="numeric"
            min={0}
            max={MAX_LOAD_LB}
            step={500}
            value={load}
            onChange={(e) => {
              onInputChange?.();
              clearError("load_weight_lb");
              setLoad(e.target.value);
            }}
            aria-invalid={Boolean(shown.load_weight_lb)}
          />
          {shown.load_weight_lb && <p className="field-error">{shown.load_weight_lb}</p>}
        </div>
      </div>
      <p className="muted small hint" id="departure-zone">
        Times use your browser's time zone ({timeZone}).
      </p>

      <fieldset className="field" disabled={disabled}>
        <legend>Weather checkpoint spacing</legend>
        <div className="segmented" role="radiogroup" aria-label="Weather checkpoint spacing">
          {INTERVALS.map((n) => (
            <label key={n} className={n === interval ? "on" : undefined}>
              <input
                type="radio"
                name="interval"
                checked={n === interval}
                onChange={() => {
                  onInputChange?.();
                  setInterval(n);
                }}
              />
              every {n} mi
            </label>
          ))}
        </div>
      </fieldset>

      <div className="actions">
        <button type="submit" className="primary" disabled={disabled}>
          {busy ? "Analyzing routes…" : resolving ? "Finding locations…" : "Find safest route"}
        </button>
        <button type="button" className="link" onClick={useExample} disabled={disabled}>
          Use example trip
        </button>
      </div>
    </form>
  );
}
