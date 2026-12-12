import { useEffect, useState } from "react";
import { addHours, formatDateTime } from "../format";
import { RISK_COLORS, RISK_LABELS } from "../riskColors";

interface Props {
  start: string;
  hours: number;
  hour: number;
  onChange: (hour: number) => void;
}

const FRAME_MS = 450;

export function ForecastSlider({ start, hours, hour, onChange }: Props) {
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    if (!playing) return;
    const id = setInterval(() => onChange(hour >= hours ? 0 : hour + 1), FRAME_MS);
    return () => clearInterval(id);
  }, [playing, hour, hours, onChange]);

  return (
    <div className="forecast">
      <div className="forecast-top">
        <button type="button" className="icon-btn" onClick={() => setPlaying((p) => !p)} aria-label={playing ? "Pause forecast animation" : "Play forecast animation"}>
          {playing ? "❚❚" : "▶"}
        </button>
        <div className="forecast-label" aria-live="polite">
          <strong>{hour === 0 ? "Departure hour" : `+${hour} h`}</strong>
          <span>{formatDateTime(addHours(start, hour))}</span>
        </div>
        <div className="legend" aria-label="Risk legend">
          {RISK_COLORS.map((c, i) => (
            <span key={c}>
              <i style={{ background: c }} />
              {RISK_LABELS[i]}
            </span>
          ))}
        </div>
      </div>
      <input
        type="range"
        min={0}
        max={hours}
        step={1}
        value={hour}
        onChange={(e) => {
          setPlaying(false);
          onChange(Number(e.target.value));
        }}
        aria-label="Forecast hour after departure"
        aria-valuetext={`${hour} hours after departure`}
      />
      <div className="ticks" aria-hidden="true">
        {[0, 12, 24, 36, 48].map((t) => (
          <span key={t}>{t}h</span>
        ))}
      </div>
    </div>
  );
}
