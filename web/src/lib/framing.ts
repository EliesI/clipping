// Formules de cadrage du moteur (clipfactory/pipeline/render/frame.py), à l'identique : la fixture
// partagée (__fixtures__/framing.json) vérifie qu'elles donnent les mêmes rectangles.
import type { Layout, Montage, Plan } from "./types";

// int() de Python : troncature vers zéro
const clamp = (v: number, lo: number, hi: number) => Math.trunc(Math.min(Math.max(v, lo), hi));
const pyRound = (v: number) => {   // round() de Python : arrondi au pair
  const f = Math.floor(v), d = v - f;
  return d > 0.5 || (d === 0.5 && f % 2 !== 0) ? f + 1 : f;
};

export function singleRect(w: number, h: number, cx: number, ch: number, outW: number, outH: number): number[] {
  ch = Math.trunc(Math.min(ch, h));
  let cw = Math.trunc(pyRound(ch * outW / outH));
  if (cw > w) { cw = w; ch = Math.trunc(pyRound(w * outH / outW)); }   // source étroite ou déjà verticale
  return [clamp(cx * w - cw / 2, 0, w - cw), 0, cw, ch];
}

export function stackRects(w: number, h: number, xs: number[], ys: number[], sizes: number[], faceFrac: number,
                           outW: number, outH: number): number[][] {
  const phOut = Math.floor(outH / 2);
  return xs.map((cx, j) => {
    let pw = Math.min(Math.max(sizes[j] * w / faceFrac, 0.28 * w), 0.625 * w);
    let ph = pw * phOut / outW;
    if (ph > h) { ph = h; pw = h * outW / phOut; }
    if (pw > w) { pw = w; ph = w * phOut / outW; }
    const pwi = Math.trunc(pw), phi = Math.trunc(ph);
    // visage dans le tiers haut du panneau
    return [clamp(cx * w - pwi / 2, 0, w - pwi), clamp(ys[j] * h - 0.4 * phi, 0, h - phi), pwi, phi];
  });
}

export interface Composition { band: number[] | null; areaH: number; panels: number[][]; }

/** Rectangles de destination [x, y, l, h] d'une image de sortie, comme compose() : le bandeau titre (s'il y en a
 * un) en haut, puis l'image cadrée sur la hauteur restante `areaH` (deux panneaux superposés en écran partagé). */
export function composeRects(layout: Layout, band: number, outW = 1080, outH = 1920): Composition {
  const areaH = outH - band;
  if (layout !== "STACK") return { band: band ? [0, 0, outW, band] : null, areaH, panels: [[0, band, outW, areaH]] };
  const ph = Math.floor(areaH / 2);
  return { band: band ? [0, 0, outW, band] : null, areaH, panels: [[0, band, outW, ph], [0, band + ph, outW, ph]] };
}

export function clipStart(plan: Pick<Plan, "start" | "fps">, trimStart: number): number {
  // même calcul que slice_plan : premier indice d'image = round((trim.start - plan.start) * fps), arrondi au pair
  return plan.start + Math.max(0, pyRound((trimStart - plan.start) * plan.fps)) / plan.fps;
}

export interface FrameSpec { layout: Layout; x: number; zoom: number; sx: number[] | null; sy: number[] | null;
  size: number[] | null; box: number[] | null; }

export function frameAt(plan: Plan, srcTime: number, montage: Pick<Montage, "framing"> | null): FrameSpec {
  const i = Math.max(0, Math.min(plan.frames - 1, Math.round((srcTime - plan.start) * plan.fps)));
  let s = plan.shots.findIndex((sh) => i < sh.b);
  if (s < 0) s = plan.shots.length - 1;
  const sh = plan.shots[s], k = Math.min(Math.max(0, i - sh.a), sh.b - sh.a - 1);
  const spec: FrameSpec = { layout: sh.layout[k], x: sh.x[k], zoom: sh.zoom[k],
    sx: sh.sx ? sh.sx.map((v) => v[k]) : null, sy: sh.sy ? sh.sy.map((v) => v[k]) : null, size: sh.size, box: sh.box };
  // même règle que apply_framing : l'instant de l'image décide du segment
  const t = plan.start + i / plan.fps;
  const seg = montage?.framing.find((g) => g.start - 1e-6 <= t && t < g.end - 1e-6);
  if (seg) {
    if (seg.layout && (seg.layout !== "STACK" || spec.sx)) spec.layout = seg.layout;
    if (seg.x != null) spec.x = seg.x;
    if (seg.zoom != null) spec.zoom = seg.zoom;
  }
  return spec;
}
