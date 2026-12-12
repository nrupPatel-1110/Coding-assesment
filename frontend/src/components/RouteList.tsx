import { memo } from "react";
import { formatDateTime, formatDuration, formatTime, sentenceMiles } from "../format";
import { RISK_LABELS, riskColor } from "../riskColors";
import type { Analysis, Checkpoint, Route } from "../types";
import { RiskBadge } from "./RiskBadge";

interface Props {
  analysis: Analysis;
  selectedId: string;
  onSelect: (id: string) => void;
  onFocusCheckpoint: (cp: Checkpoint) => void;
}

const LEVEL_KEYS = ["low", "moderate", "high", "severe", "no_travel"] as const;

function RiskBar({ route }: { route: Route }) {
  const total = route.distance_miles || 1;
  return (
    <div className="riskbar" role="img" aria-label={LEVEL_KEYS.map((k, i) => `${RISK_LABELS[i]} ${route.metrics.miles_by_level[k]} miles`).join(", ")}>
      {LEVEL_KEYS.map((k, i) => {
        const miles = route.metrics.miles_by_level[k];
        return miles > 0 ? <span key={k} style={{ width: `${(miles / total) * 100}%`, background: riskColor(i) }} title={`${RISK_LABELS[i]}: ${miles} mi`} /> : null;
      })}
    </div>
  );
}

function RouteCard({ route, selected, onSelect, onFocusCheckpoint }: { route: Route; selected: boolean; onSelect: () => void; onFocusCheckpoint: (cp: Checkpoint) => void }) {
  const m = route.metrics.miles_by_level;
  return (
    <article className={`route-card${selected ? " selected" : ""}`} aria-current={selected}>
      <button type="button" className="route-head" onClick={onSelect} aria-pressed={selected}>
        <span className="route-title">
          <strong>{route.name}</strong>
          {route.recommended && <span className="rec-badge">Recommended</span>}
        </span>
        <span className="muted via">via {route.via}</span>
      </button>

      <dl className="stats">
        <div>
          <dt>Distance</dt>
          <dd>{Math.round(route.distance_miles)} mi</dd>
        </div>
        <div>
          <dt>Drive time</dt>
          <dd>{formatDuration(route.duration_minutes)}</dd>
        </div>
        <div>
          <dt>ETA</dt>
          <dd>{formatDateTime(route.eta)}</dd>
        </div>
      </dl>

      <RiskBar route={route} />
      <ul className="miles">
        <li>
          <i style={{ background: riskColor(4) }} />No Travel {sentenceMiles(m.no_travel)}
        </li>
        <li>
          <i style={{ background: riskColor(3) }} />Severe {sentenceMiles(m.severe)}
        </li>
        <li>
          <i style={{ background: riskColor(2) }} />High {sentenceMiles(m.high)}
        </li>
        <li className="muted">Avg risk {route.metrics.avg_risk.toFixed(2)} / 4</li>
      </ul>

      <p className="reason">{route.reason}</p>
      <p className="muted summary">{route.summary}</p>

      {selected && (
        <details className="checkpoints" open>
          <summary>{route.checkpoints.length} weather checkpoints</summary>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Mile</th>
                  <th>ETA</th>
                  <th>Wind</th>
                  <th>Rain</th>
                  <th>Snow</th>
                  <th>Risk</th>
                </tr>
              </thead>
              <tbody>
                {route.checkpoints.map((cp) => (
                  <tr key={cp.index} onClick={() => onFocusCheckpoint(cp)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && onFocusCheckpoint(cp)}>
                    <td>{Math.round(cp.mile)}</td>
                    <td>{formatTime(cp.eta)}</td>
                    <td>{Math.round(cp.wind_mph)} mph</td>
                    <td>{cp.rain_in_hr.toFixed(2)}</td>
                    <td>{cp.snow_in_hr.toFixed(2)}</td>
                    <td>
                      <RiskBadge level={cp.level} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted small">Rain and snow in inches per hour. ETAs are in your local time.</p>
        </details>
      )}
    </article>
  );
}

export const RouteList = memo(function RouteList({ analysis, selectedId, onSelect, onFocusCheckpoint }: Props) {
  return (
    <section aria-label="Route options" className="route-list">
      <div className="callout">
        <strong>{analysis.routes.find((r) => r.recommended)?.name} is recommended.</strong> {analysis.recommendation_reason}
      </div>
      {analysis.routes.map((r) => (
        <RouteCard key={r.id} route={r} selected={r.id === selectedId} onSelect={() => onSelect(r.id)} onFocusCheckpoint={onFocusCheckpoint} />
      ))}
    </section>
  );
});
