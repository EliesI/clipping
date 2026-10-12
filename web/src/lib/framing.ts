// Formules de cadrage du moteur (clipfactory/pipeline/render/frame.py), à l'identique : la fixture
// partagée (__fixtures__/framing.json) vérifie qu'elles donnent les mêmes rectangles.
import type { Layout, Montage, Plan, ZoneRole, ZoneSlot } from "./types";

// int() de Python : troncature vers zéro
const clamp = (v: number, lo: number, hi: number) => Math.trunc(Math.min(Math.max(v, lo), hi));
const pyRound = (v: number) => {   // round() de Python : arrondi au pair
  const f = Math.floor(v), d = v - f;
  return d > 0.5 || (d === 0.5 && f % 2 !== 0) ? f + 1 : f;
};

/** Cadre unique centré sur `cx` ; en haut de l'image, ou centré sur `cy` (recadrage manuel) s'il est donné. */
export function singleRect(w: number, h: number, cx: number, ch: number, outW: number, outH: number,
                           cy: number | null = null): number[] {
  ch = Math.trunc(Math.min(ch, h));
  let cw = Math.trunc(pyRound(ch * outW / outH));
  if (cw > w) { cw = w; ch = Math.trunc(pyRound(w * outH / outW)); }   // source étroite ou déjà verticale
  return [clamp(cx * w - cw / 2, 0, w - cw), cy == null ? 0 : clamp(cy * h - ch / 2, 0, h - ch), cw, ch];
}

/** Écran partagé recadré à la main (panel_rects) : chaque panneau `[cx, cy, largeur]` au format d'une moitié de
 * la sortie, borné à l'image. */
export function panelRects(w: number, h: number, panels: number[][], outW: number, outH: number): number[][] {
  const phOut = Math.floor(outH / 2);
  return panels.map(([cx, cy, frac]) => {
    let pw = Math.min(Math.max(frac * w, 16), w);
    let ph = pw * phOut / outW;
    if (ph > h) { ph = h; pw = h * outW / phOut; }
    const pwi = Math.trunc(pw), phi = Math.trunc(ph);
    return [clamp(cx * w - pwi / 2, 0, w - pwi), clamp(cy * h - phi / 2, 0, h - phi), pwi, phi];
  });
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

/** Jeu sur fond flou (game_rects) : [recadrage source, destination [gauche, haut, l, h]]. */
export function gameRects(w: number, h: number, frac: number, x: number, outW: number, outH: number,
                          offsetY: number): number[][] {
  const cw = Math.max(2, Math.min(w, Math.trunc(pyRound(frac * w))));
  const cx = clamp(x * w - cw / 2, 0, w - cw);
  const dh = Math.min(outH, Math.trunc(pyRound(outW * h / cw)));
  const top = Math.max(0, Math.min(outH - dh, Math.floor((outH - dh) / 2) + offsetY));
  return [[cx, 0, cw, h], [0, top, outW, dh]];
}

/** Camsplit : recadrage de la webcam (cam_rect), légèrement rentré pour ne pas montrer son liseré. */
export function camRect(box: number[], w: number, h: number, outW: number, camH: number, inset = 0.01): number[] {
  let [bx, by, bw, bh] = box;
  bx = Math.max(0, bx); by = Math.max(0, by);
  bw = Math.max(2, Math.min(bw, w - bx)); bh = Math.max(2, Math.min(bh, h - by));
  const dx = Math.trunc(pyRound(bw * inset)), dy = Math.trunc(pyRound(bh * inset));
  bx += dx; by += dy; bw -= 2 * dx; bh -= 2 * dy;
  const target = outW / camH;
  let cw: number, ch: number;
  if (bw / bh <= target) { cw = bw; ch = Math.trunc(pyRound(bw / target)); }
  else { cw = Math.trunc(pyRound(bh * target)); ch = bh; }
  cw = Math.min(cw, bw); ch = Math.min(ch, bh);
  return [bx + Math.floor((bw - cw) / 2), by + Math.floor((bh - ch) / 2), cw, ch];
}

/** Camsplit : recadrage du jeu (game_rect), toute la hauteur, centré sur `gx`. */
export function gameRect(w: number, h: number, gx: number, outW: number, gameH: number): number[] {
  const gw = Math.min(w, Math.trunc(pyRound(h * outW / gameH)));
  const gh = gw < w ? h : Math.min(h, Math.trunc(pyRound(w * gameH / outW)));
  return [clamp(gx * w - gw / 2, 0, w - gw), Math.floor((h - gh) / 2), gw, gh];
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
  size: number[] | null; box: number[] | null;
  y: number | null;            // centre vertical du cadre unique (null : en haut)
  panels: number[][] | null;   // cadres de l'écran partagé choisis à la main
  gx: number;          // camsplit : centre horizontal du jeu (0,5 par défaut)
  segLayout: boolean;  // cadrage imposé par un segment du montage (prioritaire sur le jeu sur fond flou automatique)
  zones: ZoneSlot[] | null;           // mise en page réglée à la main (segment du montage)
  bg: "blur" | "black" | null;        // fond hors des zones
}

export function frameAt(plan: Plan, srcTime: number, montage: Pick<Montage, "framing"> | null): FrameSpec {
  const i = Math.max(0, Math.min(plan.frames - 1, Math.round((srcTime - plan.start) * plan.fps)));
  let s = plan.shots.findIndex((sh) => i < sh.b);
  if (s < 0) s = plan.shots.length - 1;
  const sh = plan.shots[s], k = Math.min(Math.max(0, i - sh.a), sh.b - sh.a - 1);
  const spec: FrameSpec = { layout: sh.layout[k], x: sh.x[k], zoom: sh.zoom[k],
    sx: sh.sx ? sh.sx.map((v) => v[k]) : null, sy: sh.sy ? sh.sy.map((v) => v[k]) : null, size: sh.size, box: sh.box,
    gx: sh.gx ? sh.gx[k] : 0.5, segLayout: false, y: sh.y?.[k] ?? null, panels: sh.panels?.[k] ?? null,
    zones: null, bg: null };
  const fx = sh.fx?.[k] ?? null;
  // même règle que apply_framing : l'instant de l'image décide du segment
  const t = plan.start + i / plan.fps;
  const seg = montage?.framing.find((g) => g.start - 1e-6 <= t && t < g.end - 1e-6);
  if (seg) {
    if (seg.layout && (seg.layout !== "STACK" || spec.sx || seg.panels)) spec.layout = seg.layout;
    if (seg.layout) spec.segLayout = true;
    // personne suivie (comme apply_framing) : cadre unique centré sur elle, sauf position choisie à la main
    if (seg.follow && fx != null && seg.x == null) { spec.x = fx; if (!seg.layout) spec.layout = "S0"; }
    if (seg.x != null) { spec.x = seg.x; spec.gx = seg.x; }   // x règle aussi le centre du jeu (camsplit)
    if (seg.zoom != null) spec.zoom = seg.zoom;
    if (seg.y != null) spec.y = seg.y;
    if (seg.panels) spec.panels = seg.panels;
    if (seg.zones != null) { spec.zones = seg.zones; spec.bg = seg.background ?? null; }
  }
  return spec;
}

// --- zones (spec 2026-10-12) : chaque mise en page = zones source → destination, comme frame.py ---------------

export interface Placement { role: ZoneRole; src: number[]; dst: number[]; sharp: number }
/** `blur` : zone de sortie couverte par le fond flou (image entière floutée) ; null : noir. */
export interface Scene { placements: Placement[]; blur: number[] | null }
/** Cadrage d'une image (une image k d'un ShotPlan) : ce que lisent scene, auto_src et zone_scene. */
export interface ShotFrame { layout: Layout; x: number; zoom: number; y: number | null; sx: number[] | null;
  sy: number[] | null; size: number[] | null; box: number[] | null; panels: number[][] | null; gx: number | null;
  zones: ZoneSlot[] | null; bg: "blur" | "black" | null }
export interface CamSpec { box: number[]; camH: number; sharpen: number }
export interface GameSpec { frac: number; offsetY: number }

/** Recadrage centré de `r` au format `aspect` (largeur / hauteur), sans étirement. */
export function coverRect([x, y, w, h]: number[], aspect: number): number[] {
  if (w / h > aspect) {
    const cw = Math.max(1, Math.trunc(pyRound(h * aspect)));
    return [x + Math.floor((w - cw) / 2), y, cw, h];
  }
  const ch = Math.max(1, Math.trunc(pyRound(w / aspect)));
  return [x, y + Math.floor((h - ch) / 2), w, ch];
}

/** Rectangle normalisé → pixels source, borné à l'image (au moins 2 px). */
export function normRect(r: number[], w: number, h: number): number[] {
  const x = clamp(r[0] * w, 0, w - 2), y = clamp(r[1] * h, 0, h - 2);
  return [x, y, Math.max(2, Math.min(Math.trunc(pyRound(r[2] * w)), w - x)),
    Math.max(2, Math.min(Math.trunc(pyRound(r[3] * h)), h - y))];
}

/** Image entière (capture) : [source, destination] comme fit_box. */
export function fitRects(w: number, h: number, box: number[] | null, outW: number, outH: number): number[][] {
  const [bx, by, bw, bh] = box ?? [0, 0, 1, 1];
  const x0 = Math.trunc(bx * w), y0 = Math.trunc(by * h), x1 = Math.trunc((bx + bw) * w), y1 = Math.trunc((by + bh) * h);
  const cw = x1 - x0, ch = y1 - y0;
  const fs = Math.min(outW / cw, outH * 0.6 / ch);
  const fw = Math.max(1, Math.trunc(cw * fs)), fh = Math.max(1, Math.trunc(ch * fs));
  return [[x0, y0, cw, ch], [Math.floor((outW - fw) / 2), Math.max(0, Math.floor((outH - fh) / 2) - 80), fw, fh]];
}

const stackOf = (w: number, h: number, f: ShotFrame, faceFrac: number, outW: number, outH: number) =>
  f.panels?.length ? panelRects(w, h, f.panels, outW, outH) : stackRects(w, h, f.sx!, f.sy!, f.size!, faceFrac, outW, outH);

/** Zones de la mise en page automatique de l'image (rendu identique à l'ancienne composition). */
export function scene(w: number, h: number, f: ShotFrame, faceFrac: number, outW = 1080, outH = 1920, band = 0,
                      cam: CamSpec | null = null, game: GameSpec | null = null): Scene {
  if (cam) {
    const gx = f.gx ?? 0.5;
    return { blur: null, placements: [
      { role: "cam", src: camRect(cam.box, w, h, outW, cam.camH), dst: [0, 0, outW, cam.camH], sharp: cam.sharpen },
      { role: "game", src: gameRect(w, h, gx, outW, outH - cam.camH), dst: [0, cam.camH, outW, outH - cam.camH], sharp: 0 }] };
  }
  const top = band, ch = outH - band;
  if (f.layout === "STACK") {
    const ph = Math.floor(ch / 2);
    return { blur: null, placements: stackOf(w, h, f, faceFrac, outW, ch).map((r, i) =>
      ({ role: `p${i}` as ZoneRole, src: r, dst: [0, top + i * ph, outW, ph], sharp: 0 })) };
  }
  if (f.layout === "FIT") {
    const [src, [x, y, dw, dh]] = fitRects(w, h, f.box, outW, ch);
    return { blur: [0, top, outW, ch], placements: [{ role: "image", src, dst: [x, top + y, dw, dh], sharp: 0 }] };
  }
  if (f.layout === "GAME") {
    const g = game ?? { frac: 0.7, offsetY: -80 };
    const [src, [x, y, dw, dh]] = gameRects(w, h, g.frac, f.x, outW, ch, g.offsetY);
    return { blur: [0, top, outW, ch], placements: [{ role: "game", src, dst: [x, top + y, dw, dh], sharp: 0 }] };
  }
  return { blur: null, placements: [{ role: "main", src: singleRect(w, h, f.x, f.zoom, outW, ch, f.y),
    dst: [0, top, outW, ch], sharp: 0 }] };
}

/** Source automatique d'une zone de rôle `role` au format de sa destination `dw` × `dh` (suit l'analyse). */
export function autoSrc(role: ZoneRole, w: number, h: number, f: ShotFrame, faceFrac: number, dw: number, dh: number,
                        base: Scene, cam: CamSpec | null): number[] {
  const single = singleRect(w, h, f.x, f.zoom, dw, dh, f.y);
  if (role === "cam" && cam) return camRect(cam.box, w, h, dw, dh);
  if (role === "game" && cam) return gameRect(w, h, f.gx ?? 0.5, dw, dh);
  if ((role === "p0" || role === "p1") && f.layout === "STACK" && (f.panels?.length || f.sx?.length)) {
    const rects = stackOf(w, h, f, faceFrac, dw, 2 * dh), i = Number(role[1]);
    if (i < rects.length) return rects[i];
  }
  const same = base.placements.find((p) => p.role === role);
  if (same && (role === "image" || role === "game")) return coverRect(same.src, dw / dh);
  return single;
}

/** Mise en page de l'image : réglée à la main (zones du segment) ou automatique. */
export function zoneScene(w: number, h: number, f: ShotFrame, faceFrac: number, outW: number, outH: number, band: number,
                          cam: CamSpec | null, game: GameSpec | null): Scene {
  const base = scene(w, h, f, faceFrac, outW, outH, band, cam, game);
  if (!f.zones) return base;
  const placements = f.zones.map((z): Placement => {
    const [, , dw, dh] = z.dst;
    const src = z.src ? coverRect(normRect(z.src, w, h), dw / dh) : autoSrc(z.role, w, h, f, faceFrac, dw, dh, base, cam);
    return { role: z.role, src, dst: [...z.dst], sharp: cam && z.role === "cam" ? cam.sharpen : 0 };
  });
  return { placements, blur: f.bg === "black" ? null : [0, 0, outW, outH] };
}
