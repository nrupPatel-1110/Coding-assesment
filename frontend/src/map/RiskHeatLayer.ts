import L from "leaflet";
import { scoreToRgb } from "../riskColors";
import type { HeatPoint } from "../types";

const METERS_PER_MILE = 1609.344;
const MIN_RADIUS_PX = 16;
const MAX_RADIUS_PX = 600;

export interface RiskHeatOptions {
  /** How far (miles) each forecast point influences the map around it. */
  radiusMiles: number;
  /** Peak opacity of the overlay (0-1). */
  opacity: number;
}

/** Leaflet's zoom-animation internals aren't in its public typings. */
interface LeafletInternals {
  _getCenterOffset(latlng: L.LatLng): L.Point;
  _getMapPanePos(): L.Point;
}

/**
 * Canvas layer that colours the corridor by forecast risk rather than by how many points are nearby.
 *
 * Each forecast point adds a smooth round kernel to a coarse grid. A cell keeps the weighted average
 * of the risk scores that reach it, plus a coverage value that fades the colour out away from the
 * route. The small grid is then scaled up with smoothing, which is cheap enough to redraw while the
 * slider is being dragged.
 */
export class RiskHeatLayer extends L.Layer {
  private map: L.Map | null = null;
  private canvas: HTMLCanvasElement | null = null;
  private scratch = document.createElement("canvas");
  private points: HeatPoint[] = [];
  private hour = 0;
  private frame = 0;
  private opts: RiskHeatOptions;
  private pane = "heatPane";

  constructor(options: Partial<RiskHeatOptions> = {}) {
    super();
    this.opts = { radiusMiles: 28, opacity: 0.62, ...options };
  }

  onAdd(map: L.Map): this {
    this.map = map;
    const pane = map.getPane(this.pane) ?? map.createPane(this.pane);
    pane.style.zIndex = "350"; // above tiles (200), below route lines (400+)
    pane.style.pointerEvents = "none";

    const canvas = L.DomUtil.create("canvas", "leaflet-zoom-animated") as HTMLCanvasElement;
    canvas.style.pointerEvents = "none";
    pane.appendChild(canvas);
    this.canvas = canvas;

    map.on("moveend", this.reset, this);
    if (map.options.zoomAnimation && L.Browser.any3d) map.on("zoomanim", this.animateZoom, this);
    this.reset();
    return this;
  }

  onRemove(map: L.Map): this {
    map.off("moveend", this.reset, this);
    map.off("zoomanim", this.animateZoom, this);
    cancelAnimationFrame(this.frame);
    this.canvas?.remove();
    this.canvas = null;
    this.map = null;
    return this;
  }

  setPoints(points: HeatPoint[]): void {
    this.points = points;
    this.schedule();
  }

  setHour(hour: number): void {
    if (hour === this.hour) return;
    this.hour = hour;
    this.schedule();
  }

  /** Nearest forecast point to a location within the influence radius (for click inspection). */
  nearest(latlng: L.LatLng): HeatPoint | null {
    let best: HeatPoint | null = null;
    let bestDist = this.opts.radiusMiles * METERS_PER_MILE;
    for (const p of this.points) {
      const d = latlng.distanceTo([p.lat, p.lon]);
      if (d < bestDist) {
        bestDist = d;
        best = p;
      }
    }
    return best;
  }

  private reset = (): void => {
    if (!this.map || !this.canvas) return;
    const topLeft = this.map.containerPointToLayerPoint([0, 0]);
    L.DomUtil.setPosition(this.canvas, topLeft);
    const size = this.map.getSize();
    if (this.canvas.width !== size.x || this.canvas.height !== size.y) {
      this.canvas.width = size.x;
      this.canvas.height = size.y;
    }
    this.draw();
  };

  private animateZoom = (e: L.ZoomAnimEvent): void => {
    if (!this.map || !this.canvas) return;
    const internals = this.map as unknown as LeafletInternals;
    const scale = this.map.getZoomScale(e.zoom, this.map.getZoom());
    const offset = internals._getCenterOffset(e.center).multiplyBy(-scale).subtract(internals._getMapPanePos());
    L.DomUtil.setTransform(this.canvas, offset, scale);
  };

  private schedule(): void {
    if (this.frame) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = 0;
      this.draw();
    });
  }

  private draw(): void {
    const { map, canvas } = this;
    if (!map || !canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const W = canvas.width;
    const H = canvas.height;
    ctx.clearRect(0, 0, W, H);
    if (!this.points.length || !W || !H) return;

    // Kernel radius in pixels at this zoom/latitude.
    const center = map.getCenter();
    const metersPerPx = (40_075_016.686 * Math.cos((center.lat * Math.PI) / 180)) / (256 * 2 ** map.getZoom());
    const radius = Math.max(MIN_RADIUS_PX, Math.min(MAX_RADIUS_PX, (this.opts.radiusMiles * METERS_PER_MILE) / metersPerPx));
    const cell = Math.max(6, Math.round(radius / 22));
    const cols = Math.ceil(W / cell);
    const rows = Math.ceil(H / cell);

    const cover = new Float32Array(cols * rows);
    const numer = new Float32Array(cols * rows);
    const denom = new Float32Array(cols * rows);
    const r2cells = (radius / cell) ** 2;
    const rc = Math.ceil(radius / cell);

    const h = this.hour;
    for (const p of this.points) {
      const pt = map.latLngToContainerPoint([p.lat, p.lon]);
      if (pt.x < -radius || pt.y < -radius || pt.x > W + radius || pt.y > H + radius) continue;
      const score = p.score[Math.min(h, p.score.length - 1)];
      const emphasis = 1 + score; // riskier points count for more, so hot spots don't get averaged away
      const cx = pt.x / cell;
      const cy = pt.y / cell;
      const x0 = Math.max(0, Math.floor(cx - rc));
      const x1 = Math.min(cols - 1, Math.ceil(cx + rc));
      const y0 = Math.max(0, Math.floor(cy - rc));
      const y1 = Math.min(rows - 1, Math.ceil(cy + rc));
      for (let y = y0; y <= y1; y++) {
        const dy = y + 0.5 - cy;
        for (let x = x0; x <= x1; x++) {
          const dx = x + 0.5 - cx;
          const q = (dx * dx + dy * dy) / r2cells;
          if (q >= 1) continue;
          const w = (1 - q) * (1 - q); // bisquare kernel
          const i = y * cols + x;
          cover[i] += w;
          numer[i] += w * emphasis * score;
          denom[i] += w * emphasis;
        }
      }
    }

    const scratch = this.scratch;
    if (scratch.width !== cols || scratch.height !== rows) {
      scratch.width = cols;
      scratch.height = rows;
    }
    const sctx = scratch.getContext("2d");
    if (!sctx) return;
    const image = sctx.createImageData(cols, rows);
    const data = image.data;
    const maxAlpha = this.opts.opacity * 255;
    for (let i = 0; i < cover.length; i++) {
      const c = cover[i];
      if (c < 0.01) continue;
      const [r, g, b] = scoreToRgb(numer[i] / denom[i]);
      const o = i * 4;
      data[o] = r;
      data[o + 1] = g;
      data[o + 2] = b;
      data[o + 3] = Math.min(1, c / 0.55) * maxAlpha;
    }
    sctx.putImageData(image, 0, 0);

    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(scratch, 0, 0, cols, rows, 0, 0, cols * cell, rows * cell);
  }
}
