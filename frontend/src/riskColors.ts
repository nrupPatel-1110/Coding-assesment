import type { RiskLevel } from "./types";

export const RISK_LABELS = ["Low", "Moderate", "High", "Severe", "No Travel"] as const;

/** One palette shared by route lines, markers, badges and the heatmap (colour-blind-safe-ish ramp). */
export const RISK_COLORS = ["#2e9e5b", "#e6c229", "#f08a24", "#d62f3a", "#6a1b9a"] as const;

export function riskColor(level: RiskLevel | number): string {
  return RISK_COLORS[Math.max(0, Math.min(4, Math.round(level)))];
}

const RAMP = RISK_COLORS.map((hex) => [parseInt(hex.slice(1, 3), 16), parseInt(hex.slice(3, 5), 16), parseInt(hex.slice(5, 7), 16)]);

/** Continuous 0-4 score -> RGB, interpolating between the level colours. */
export function scoreToRgb(score: number): [number, number, number] {
  const s = Math.max(0, Math.min(4, score));
  const i = Math.min(3, Math.floor(s));
  const t = s - i;
  const a = RAMP[i];
  const b = RAMP[i + 1];
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
}
