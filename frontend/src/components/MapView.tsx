import L from "leaflet";
import { memo, useEffect, useMemo, useRef } from "react";
import { CircleMarker, MapContainer, Marker, Polyline, Popup, TileLayer, Tooltip, useMap } from "react-leaflet";
import { formatDateTime } from "../format";
import { RiskHeatLayer } from "../map/RiskHeatLayer";
import { RISK_LABELS, riskColor } from "../riskColors";
import type { Analysis, Checkpoint, HeatmapData, Route } from "../types";
import { RiskBadge } from "./RiskBadge";

export interface Focus {
  lat: number;
  lon: number;
  nonce: number;
}

interface Props {
  analysis: Analysis | null;
  selectedId: string | null;
  heat: HeatmapData | null;
  hour: number;
  heatVisible: boolean;
  focus: Focus | null;
  onSelectRoute: (id: string) => void;
}

const US_CENTER: L.LatLngTuple = [39.5, -98.35];

// Helpers that need the map instance, so they live inside <MapContainer>.
function FitToRoutes({ analysis }: { analysis: Analysis | null }) {
  const map = useMap();
  useEffect(() => {
    if (!analysis) return;
    const bounds = L.latLngBounds([]);
    for (const r of analysis.routes) for (const s of r.segments) for (const p of s.path) bounds.extend(p);
    if (bounds.isValid()) map.fitBounds(bounds, { padding: [48, 48], maxZoom: 11 });
  }, [analysis, map]);
  return null;
}

function FlyToFocus({ focus }: { focus: Focus | null }) {
  const map = useMap();
  useEffect(() => {
    if (focus) map.flyTo([focus.lat, focus.lon], Math.max(map.getZoom(), 9), { duration: 0.6 });
  }, [focus, map]);
  return null;
}

function HeatOverlay({ heat, hour, visible }: { heat: HeatmapData | null; hour: number; visible: boolean }) {
  const map = useMap();
  const layerRef = useRef<RiskHeatLayer | null>(null);
  const hourRef = useRef(hour);
  hourRef.current = hour;

  useEffect(() => {
    const layer = new RiskHeatLayer();
    layerRef.current = layer;
    if (visible) layer.addTo(map);
    return () => {
      layer.remove();
      layerRef.current = null;
    };
    // The layer is created once; visibility is toggled below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map]);

  useEffect(() => {
    const layer = layerRef.current;
    if (!layer) return;
    if (visible && !map.hasLayer(layer)) layer.addTo(map);
    if (!visible && map.hasLayer(layer)) layer.remove();
  }, [visible, map]);

  useEffect(() => {
    layerRef.current?.setPoints(heat?.points ?? []);
  }, [heat]);

  useEffect(() => {
    layerRef.current?.setHour(hour);
  }, [hour]);

  // Click anywhere near the corridor to read the forecast at the selected hour.
  useEffect(() => {
    const onClick = (e: L.LeafletMouseEvent) => {
      const layer = layerRef.current;
      if (!layer || !visible) return;
      const p = layer.nearest(e.latlng);
      if (!p) return;
      const h = Math.min(hourRef.current, p.level.length - 1);
      L.popup({ closeButton: false })
        .setLatLng(e.latlng)
        .setContent(
          `<div class="heat-pop"><strong>${RISK_LABELS[p.level[h]]}</strong><br/>Wind ${p.wind[h]} mph<br/>Rain ${p.rain[h].toFixed(2)} in/hr<br/>Snow ${p.snow[h].toFixed(2)} in/hr</div>`,
        )
        .openOn(map);
    };
    map.on("click", onClick);
    return () => {
      map.off("click", onClick);
    };
  }, [map, visible]);

  return null;
}

interface RouteHandles {
  casings: (L.Polyline | null)[];
  lines: (L.Polyline | null)[];
}

const RouteLayers = memo(function RouteLayers({ routes, selectedId, onSelect }: { routes: Route[]; selectedId: string | null; onSelect: (id: string) => void }) {
  const handles = useRef(new Map<string, RouteHandles>());

  // Leaflet stacks paths in the order they were added, not in React's order. This effect runs after
  // every route's layers exist, so the selected route (white casing first, then its coloured line)
  // can be lifted above the others both on first render and whenever the selection changes.
  useEffect(() => {
    const selected = selectedId ? handles.current.get(selectedId) : undefined;
    if (!selected) return;
    for (const layer of [...selected.casings, ...selected.lines]) layer?.bringToFront();
  }, [routes, selectedId]);

  return (
    <>
      {routes.map((route) => {
        if (!handles.current.has(route.id)) handles.current.set(route.id, { casings: [], lines: [] });
        return <RouteLines key={route.id} route={route} selected={route.id === selectedId} handles={handles.current.get(route.id)!} onSelect={onSelect} />;
      })}
    </>
  );
});

function RouteLines({ route, selected, handles, onSelect }: { route: Route; selected: boolean; handles: RouteHandles; onSelect: (id: string) => void }) {
  const eventHandlers = useMemo(() => ({ click: () => onSelect(route.id) }), [onSelect, route.id]);

  return (
    <>
      {selected &&
        route.segments.map((s, i) => (
          <Polyline
            key={`casing-${i}`}
            ref={(layer) => {
              handles.casings[i] = layer;
            }}
            positions={s.path}
            pathOptions={{ color: "#fff", weight: 11, opacity: 0.95, lineCap: "round", lineJoin: "round" }}
            interactive={false}
          />
        ))}
      {route.segments.map((s, i) => (
        <Polyline
          key={i}
          ref={(layer) => {
            handles.lines[i] = layer;
          }}
          positions={s.path}
          pathOptions={{
            color: riskColor(s.level),
            weight: selected ? 7 : 4,
            opacity: selected ? 1 : 0.6,
            lineCap: "round",
            lineJoin: "round",
            bubblingMouseEvents: false,
          }}
          eventHandlers={eventHandlers}
        >
          <Tooltip sticky>
            {route.name}
            {route.recommended ? " (recommended)" : ""}: {RISK_LABELS[s.level]}
          </Tooltip>
        </Polyline>
      ))}
    </>
  );
}

const CheckpointMarkers = memo(function CheckpointMarkers({ route }: { route: Route | undefined }) {
  if (!route) return null;
  return (
    <>
      {route.checkpoints.map((cp) => (
        <CheckpointMarker key={`${route.id}-${cp.index}`} cp={cp} routeName={route.name} />
      ))}
    </>
  );
});

function CheckpointMarker({ cp, routeName }: { cp: Checkpoint; routeName: string }) {
  return (
    <CircleMarker center={[cp.lat, cp.lon]} radius={6} pathOptions={{ color: "#fff", weight: 2, fillColor: riskColor(cp.level), fillOpacity: 1, bubblingMouseEvents: false }}>
      <Popup>
        <div className="cp-pop">
          <div className="cp-pop-head">
            <strong>
              {routeName} · mile {Math.round(cp.mile)}
            </strong>
            <RiskBadge level={cp.level} />
          </div>
          <div>ETA {formatDateTime(cp.eta, true)}</div>
          <table>
            <tbody>
              <tr>
                <td>Wind</td>
                <td>
                  {cp.wind_mph.toFixed(0)} mph <small>(gusts {cp.gust_mph.toFixed(0)})</small>
                </td>
                <td>{RISK_LABELS[cp.wind_level]}</td>
              </tr>
              <tr>
                <td>Rain</td>
                <td>{cp.rain_in_hr.toFixed(2)} in/hr</td>
                <td>{RISK_LABELS[cp.rain_level]}</td>
              </tr>
              <tr>
                <td>Snow</td>
                <td>{cp.snow_in_hr.toFixed(2)} in/hr</td>
                <td>{RISK_LABELS[cp.snow_level]}</td>
              </tr>
            </tbody>
          </table>
          <small>Represents ~{cp.covers_miles.toFixed(0)} mi of road</small>
        </div>
      </Popup>
    </CircleMarker>
  );
}

const endpointIcon = (letter: string) => L.divIcon({ className: "endpoint-icon", html: `<span>${letter}</span>`, iconSize: [30, 30], iconAnchor: [15, 15] });

export function MapView({ analysis, selectedId, heat, hour, heatVisible, focus, onSelectRoute }: Props) {
  const selected = analysis?.routes.find((r) => r.id === selectedId);
  const icons = useMemo(() => ({ a: endpointIcon("A"), b: endpointIcon("B") }), []);

  return (
    <MapContainer center={US_CENTER} zoom={4} minZoom={3} className="map" zoomControl worldCopyJump preferCanvas={false}>
      <TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" maxZoom={19} />
      <HeatOverlay heat={heat} hour={hour} visible={heatVisible} />
      {analysis && (
        <>
          <RouteLayers routes={analysis.routes} selectedId={selectedId} onSelect={onSelectRoute} />
          <CheckpointMarkers route={selected} />
          <Marker position={[analysis.origin.lat, analysis.origin.lon]} icon={icons.a} zIndexOffset={1000}>
            <Tooltip direction="top" offset={[0, -14]}>
              {analysis.origin.label}
            </Tooltip>
          </Marker>
          <Marker position={[analysis.destination.lat, analysis.destination.lon]} icon={icons.b} zIndexOffset={1000}>
            <Tooltip direction="top" offset={[0, -14]}>
              {analysis.destination.label}
            </Tooltip>
          </Marker>
        </>
      )}
      <FitToRoutes analysis={analysis} />
      <FlyToFocus focus={focus} />
    </MapContainer>
  );
}
