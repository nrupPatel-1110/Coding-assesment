import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, analyzeTrip, fetchHeatmap } from "./api";
import { ForecastSlider } from "./components/ForecastSlider";
import { MapView, type Focus } from "./components/MapView";
import { RouteList } from "./components/RouteList";
import { TripForm } from "./components/TripForm";
import type { Analysis, Checkpoint, HeatmapData, TripInput } from "./types";

type Status = "idle" | "loading" | "error";
type HeatStatus = "idle" | "loading" | "error" | "ready";

export default function App() {
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [status, setStatus] = useState<Status>("idle");
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>();
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const [heat, setHeat] = useState<HeatmapData | null>(null);
  const [heatStatus, setHeatStatus] = useState<HeatStatus>("idle");
  const [heatVisible, setHeatVisible] = useState(true);
  const [hour, setHour] = useState(0);
  const [focus, setFocus] = useState<Focus | null>(null);

  const analysisAbort = useRef<AbortController | null>(null);
  const heatAbort = useRef<AbortController | null>(null);

  const loadHeatmap = useCallback((a: Analysis) => {
    heatAbort.current?.abort();
    const controller = new AbortController();
    heatAbort.current = controller;
    setHeatStatus("loading");
    fetchHeatmap(a.corridor_points, a.departure, a.load_weight_lb, controller.signal)
      .then((data) => {
        setHeat(data);
        setHeatStatus("ready");
      })
      .catch((err: Error) => {
        if (err.name !== "AbortError") setHeatStatus("error");
      });
  }, []);

  const onSubmit = useCallback(
    (input: TripInput) => {
      analysisAbort.current?.abort();
      heatAbort.current?.abort();
      const controller = new AbortController();
      analysisAbort.current = controller;
      setStatus("loading");
      setError(null);
      setFieldErrors(undefined);
      setAnalysis(null);
      setSelectedId(null);
      setHeat(null);
      setHeatStatus("idle");
      setHour(0);
      setFocus(null);

      analyzeTrip(input, controller.signal)
        .then((result) => {
          setAnalysis(result);
          setSelectedId(result.recommended_route_id);
          setStatus("idle");
          loadHeatmap(result);
        })
        .catch((err: Error) => {
          if (err.name === "AbortError") return;
          setStatus("error");
          setError(err.message);
          if (err instanceof ApiError) setFieldErrors(err.details);
        });
    },
    [loadHeatmap],
  );

  useEffect(
    () => () => {
      analysisAbort.current?.abort();
      heatAbort.current?.abort();
    },
    [],
  );

  const focusCheckpoint = useCallback((cp: Checkpoint) => setFocus({ lat: cp.lat, lon: cp.lon, nonce: Date.now() }), []);

  const busy = status === "loading";

  return (
    <div className="app">
      <aside className="sidebar">
        <header>
          <h1>Weather-aware truck routing</h1>
          <p className="muted">Compare three routes by weather risk at the time you'll actually be there.</p>
        </header>

        <TripForm
          busy={busy}
          serverErrors={fieldErrors}
          onSubmit={onSubmit}
          onInputChange={() => {
            setError(null);
            setFieldErrors(undefined);
            if (status === "error") setStatus("idle");
          }}
          onValidationError={() => {
            heatAbort.current?.abort();
            setError(null);
            setFieldErrors(undefined);
            setStatus("idle");
            setAnalysis(null);
            setSelectedId(null);
            setHeat(null);
            setHeatStatus("idle");
            setFocus(null);
          }}
        />

        {error && (
          <div className="alert" role="alert">
            {error}
          </div>
        )}
        {busy && <p className="muted loading">Finding routes and checking the forecast along each one…</p>}

        {analysis && selectedId && (
          <p className="trip-line">
            <strong>{analysis.origin.label}</strong> to <strong>{analysis.destination.label}</strong>
          </p>
        )}
        {analysis && selectedId && (
          <RouteList analysis={analysis} selectedId={selectedId} onSelect={setSelectedId} onFocusCheckpoint={focusCheckpoint} />
        )}
      </aside>

      <main className="map-wrap">
        <MapView analysis={analysis} selectedId={selectedId} heat={heat} hour={hour} heatVisible={heatVisible} focus={focus} onSelectRoute={setSelectedId} />

        {analysis && (
          <div className="map-panel">
            <div className="map-panel-head">
              <strong>Weather heatmap</strong>
              <label className="toggle">
                <input type="checkbox" checked={heatVisible} onChange={(e) => setHeatVisible(e.target.checked)} />
                Show
              </label>
            </div>
            {heatStatus === "loading" && <p className="muted small">Loading 48-hour corridor forecast…</p>}
            {heatStatus === "error" && (
              <p className="small">
                Couldn't load the forecast heatmap.{" "}
                <button type="button" className="link" onClick={() => loadHeatmap(analysis)}>
                  Retry
                </button>
              </p>
            )}
            {heat && <ForecastSlider start={heat.start} hours={heat.hours} hour={hour} onChange={setHour} />}
            {heat && <p className="muted small">Click the corridor to read the forecast at that spot.</p>}
          </div>
        )}
        {busy && <div className="map-busy" aria-hidden="true"><span className="spinner big" /></div>}
      </main>
    </div>
  );
}
