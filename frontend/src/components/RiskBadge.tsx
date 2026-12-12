import { RISK_LABELS, riskColor } from "../riskColors";

export function RiskBadge({ level }: { level: number }) {
  const color = riskColor(level);
  return (
    <span className="badge" style={{ background: color, color: level === 1 ? "#2b2500" : "#fff" }}>
      {RISK_LABELS[level]}
    </span>
  );
}
