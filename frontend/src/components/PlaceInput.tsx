import { useEffect, useId, useRef, useState } from "react";
import { searchPlaces } from "../api";
import { useDebounced } from "../hooks";
import type { Place } from "../types";

interface Props {
  label: string;
  value: string;
  placeholder?: string;
  disabled?: boolean;
  error?: string;
  onTextChange: (text: string) => void;
  onSelect: (place: Place) => void;
}

// Quick picks make the location fields useful before the user starts typing.
// Free-text search remains available for any location through the geocoder.
const QUICK_PLACES: Place[] = [
  { label: "Chicago, Illinois", lat: 41.8781, lon: -87.6298 },
  { label: "Denver, Colorado", lat: 39.7392, lon: -104.9903 },
  { label: "Dallas, Texas", lat: 32.7767, lon: -96.797 },
  { label: "Houston, Texas", lat: 29.7604, lon: -95.3698 },
  { label: "Los Angeles, California", lat: 34.0522, lon: -118.2437 },
  { label: "New York, New York", lat: 40.7128, lon: -74.006 },
  { label: "Atlanta, Georgia", lat: 33.749, lon: -84.388 },
  { label: "Seattle, Washington", lat: 47.6062, lon: -122.3321 },
];

/** Text input with debounced typeahead suggestions (ARIA combobox pattern). */
export function PlaceInput({ label, value, placeholder, disabled = false, error, onTextChange, onSelect }: Props) {
  const id = useId();
  const listId = `${id}-list`;
  const [suggestions, setSuggestions] = useState<Place[]>([]);
  const [suggestionQuery, setSuggestionQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [loading, setLoading] = useState(false);
  const justPicked = useRef<string | null>(null);
  const debounced = useDebounced(value.trim(), 350);
  const currentQuery = value.trim();
  const suggestionsAreCurrent = currentQuery === debounced && currentQuery === suggestionQuery;
  const visibleSuggestions = currentQuery ? (suggestionsAreCurrent ? suggestions : []) : QUICK_PLACES;

  useEffect(() => {
    // Don't re-query right after the user picked a suggestion (the text then equals its label).
    if (disabled || debounced.length < 3 || justPicked.current === debounced) {
      setSuggestions([]);
      setSuggestionQuery("");
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setSuggestions([]);
    setSuggestionQuery("");
    setLoading(true);
    searchPlaces(debounced, controller.signal)
      .then((results) => {
        setSuggestions(results);
        setSuggestionQuery(debounced);
        setActive(-1);
      })
      .catch((err: Error) => {
        if (err.name !== "AbortError") setSuggestions([]);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [debounced, disabled]);

  const pick = (place: Place) => {
    justPicked.current = place.label.trim();
    onSelect(place);
    setOpen(false);
    setSuggestions([]);
    setSuggestionQuery("");
    setActive(-1);
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && open) {
      e.preventDefault();
      if (active >= 0 && visibleSuggestions.length > 0) pick(visibleSuggestions[active]);
      else if (visibleSuggestions.length > 0) setActive(0);
      return;
    }
    if (!open || visibleSuggestions.length === 0) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((a) => (a + 1) % visibleSuggestions.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((a) => (a <= 0 ? visibleSuggestions.length - 1 : a - 1));
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  };

  return (
    <div className="field place-field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="text"
        disabled={disabled}
        autoComplete="off"
        role="combobox"
        aria-expanded={open && visibleSuggestions.length > 0}
        aria-controls={listId}
        aria-activedescendant={active >= 0 ? `${listId}-${active}` : undefined}
        aria-autocomplete="list"
        aria-invalid={Boolean(error)}
        placeholder={placeholder}
        value={value}
        onChange={(e) => {
          justPicked.current = null;
          onTextChange(e.target.value);
          setOpen(true);
        }}
        onFocus={() => {
          setActive(-1);
          setOpen(true);
        }}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
      />
      {loading && <span className="spinner" aria-hidden="true" />}
      {!disabled && open && visibleSuggestions.length > 0 && (
        <ul className="suggestions" id={listId} role="listbox">
          {!value.trim() && <li className="suggestions-heading" role="presentation">Popular locations</li>}
          {visibleSuggestions.map((s, i) => (
            <li
              key={`${s.lat},${s.lon},${s.label}-${i}`}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              className={i === active ? "active" : undefined}
              onMouseDown={(e) => {
                e.preventDefault();
                pick(s);
              }}
              onMouseEnter={() => setActive(i)}
            >
              {s.label}
            </li>
          ))}
        </ul>
      )}
      {error && <p className="field-error">{error}</p>}
    </div>
  );
}
