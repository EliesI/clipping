// Zones des mises en page et incrustations sur l'aperçu : figer la mise en page du segment, déplacer,
// redimensionner (aimantation), limite entre deux zones empilées, source fixe ou automatique, ordre, fond.
// Destinations en pixels de sortie entiers (1080 × 1920), sources normalisées (comme le modèle du moteur).
import { OUT_H, OUT_W, type Composed } from "./compose";
import type { Action } from "./montage";
import { segmentAt, updateTargets } from "./reframe";
import type { EditorData, FramingSegment, Montage, Overlay, ZoneSlot } from "./types";

export const MIN_ZONE = 16, MAX_ZONES = 6, MAX_OVERLAYS = 20;
const SNAP = 16;
export type Guides = { x: number | null; y: number | null };

const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), hi);
const r4 = (v: number) => Math.round(v * 10000) / 10000;

export const zoneIndex = (id: string) => (id.startsWith("zone") ? Number(id.slice(4)) : -1);
export const overlayIndex = (id: string) => (id.startsWith("overlay") ? Number(id.slice(7)) : -1);

/** Rectangle source en pixels → normalisé, dans l'image. */
export function toNorm([x, y, w, h]: number[], sw: number, sh: number): number[] {
  const nx = r4(clamp(x / sw, 0, 1)), ny = r4(clamp(y / sh, 0, 1));
  return [nx, ny, Math.max(1e-4, Math.min(r4(w / sw), r4(1 - nx))), Math.max(1e-4, Math.min(r4(h / sh), r4(1 - ny)))];
}

/** Zones de l'image affichée : celles du segment si elles sont figées, sinon les placements automatiques (source
 *  automatique). */
export function currentSlots(c: Composed): ZoneSlot[] {
  return c.zoned && c.f.zones ? c.f.zones.map((z) => ({ ...z, dst: [...z.dst], src: z.src ? [...z.src] : null }))
    : c.scene.placements.map((p) => ({ role: p.role, dst: [...p.dst], src: null }));
}

/** Retouche du segment de cadrage sous l'image (créé s'il n'existe pas) : `fn` reçoit les zones figées. */
function segEdit(data: EditorData, m: Montage, c: Composed,
                 fn: (slots: ZoneSlot[], seg: FramingSegment) => Partial<FramingSegment> | null): Action | null {
  const target = segmentAt(data, m, c.t);
  if (!target) return null;
  const patch = fn(currentSlots(c), target.seg);
  if (!patch) return null;
  return { type: "setFraming", framing: updateTargets(m, [target], (seg) => {
    const out: FramingSegment = { ...seg, ...patch };
    if (out.zones === undefined) delete out.zones;
    if (out.background === undefined) delete out.background;
    return out;
  }) };
}

/** Zones du segment après `fn` (la première retouche fige toute la mise en page de l'image). */
export function zonesAction(data: EditorData, m: Montage, c: Composed, fn: (slots: ZoneSlot[]) => ZoneSlot[] | null): Action | null {
  return segEdit(data, m, c, (slots) => { const z = fn(slots); return z ? { zones: z } : null; });
}

const setSlot = (i: number, patch: Partial<ZoneSlot>) => (slots: ZoneSlot[]) =>
  slots[i] ? slots.map((z, k) => (k === i ? { ...z, ...patch } : z)) : null;

export const zoneDst = (data: EditorData, m: Montage, c: Composed, i: number, dst: number[]) =>
  zonesAction(data, m, c, setSlot(i, { dst }));
export const zoneSource = (data: EditorData, m: Montage, c: Composed, i: number, src: number[] | null) =>
  zonesAction(data, m, c, setSlot(i, { src }));
export const zoneRemove = (data: EditorData, m: Montage, c: Composed, i: number) =>
  zonesAction(data, m, c, (s) => (s[i] ? s.filter((_, k) => k !== i) : null));
/** Zone avancée (`dir` = 1, plus devant) ou reculée d'un cran dans l'empilement. */
export const zoneOrder = (data: EditorData, m: Montage, c: Composed, i: number, dir: 1 | -1) =>
  zonesAction(data, m, c, (s) => reorder(s, i, dir));
/** Fond hors des zones (fige la mise en page : sans zones, le fond ne s'applique pas). */
export const zoneBackground = (data: EditorData, m: Montage, c: Composed, bg: "blur" | "black") =>
  segEdit(data, m, c, (slots) => ({ zones: slots, background: bg === "blur" ? null : bg }));
/** Mise en page d'origine : zones et fond retirés du segment. */
export function zoneReset(data: EditorData, m: Montage, c: Composed): Action | null {
  if (!c.zoned) return null;
  const target = segmentAt(data, m, c.t);
  if (target?.index != null) {   // segment qui ne servait qu'aux zones : retiré
    const rest = Object.entries(target.seg).filter(([k, v]) => !["start", "end", "zones", "background"].includes(k) && v != null);
    if (!rest.length) return { type: "removeSegment", index: target.index };
  }
  return segEdit(data, m, c, () => ({ zones: undefined, background: undefined }));
}

function reorder<T>(list: T[], i: number, dir: 1 | -1): T[] | null {
  const j = i + dir;
  if (!list[i] || j < 0 || j >= list.length) return null;
  const out = [...list];
  [out[i], out[j]] = [out[j], out[i]];
  return out;
}

export const overlayOrder = (m: Montage, i: number, dir: 1 | -1): Action | null => {
  const items = reorder(m.overlays ?? [], i, dir);
  return items ? { type: "setList", key: "overlays", items } : null;
};

/** Source d'une incrustation redécoupée : la destination garde sa largeur et prend le format de la source. */
export function overlaySource(m: Montage, i: number, src: number[], sw: number, sh: number): Action | null {
  const o = m.overlays?.[i];
  if (!o) return null;
  const [x, y, w] = o.dst;
  const dst = fitDst(w, (src[2] * sw) / (src[3] * sh));
  dst[0] = clamp(x, 0, OUT_W - dst[2]); dst[1] = clamp(y, 0, OUT_H - dst[3]);
  return { type: "updateItem", key: "overlays", index: i, patch: { src, dst } };
}

/** Destination de largeur `w` au format `aspect`, bornée à la sortie (au moins 16 px), centrée. */
function fitDst(w: number, aspect: number): number[] {
  let dw = Math.round(clamp(w, MIN_ZONE, OUT_W)), dh = Math.round(dw / aspect);
  if (dh > OUT_H) { dh = OUT_H; dw = Math.round(OUT_H * aspect); }
  if (dh < MIN_ZONE) { dh = MIN_ZONE; dw = Math.min(OUT_W, Math.round(MIN_ZONE * aspect)); }
  dw = clamp(dw, MIN_ZONE, OUT_W);
  return [Math.floor((OUT_W - dw) / 2), Math.floor((OUT_H - dh) / 2), dw, dh];
}

/** Incrustation posée au centre de l'aperçu (540 px de large, au format de la source), de la tête de lecture à
 *  +10 s, dans les bornes du clip (temps source). */
export function newOverlay(src: number[], sw: number, sh: number, t: number, trim: Montage["trim"]): Overlay {
  // arrondi au millième, sans sortir des bornes du clip (début 44,0333… : pas 44,033)
  const start = Math.max(trim.start, Math.round(clamp(t, trim.start, Math.max(trim.start, trim.end - 0.5)) * 1000) / 1000);
  return { start, end: Math.min(trim.end, Math.round((start + 10) * 1000) / 1000), src,
    dst: fitDst(540, (src[2] * sw) / (src[3] * sh)) };
}

export const LOGO_W = 240, LOGO_MARGIN = 40;
const FULL = [0, 0, 1, 1];

/** Logo : image importée `asset` (`iw` × `ih` px) posée en haut à droite (240 px de large, à son format, marge de
 *  40 px), sur toute la durée du clip. */
export function newLogo(asset: string, iw: number, ih: number, trim: Montage["trim"]): Overlay {
  const dst = fitDst(LOGO_W, iw / ih);
  dst[0] = OUT_W - LOGO_MARGIN - dst[2]; dst[1] = Math.min(LOGO_MARGIN, OUT_H - dst[3]);
  return { start: trim.start, end: trim.end, src: [...FULL], dst, asset, fade: 0 };
}

/** Autre image pour l'incrustation `i` : image entière, même largeur et même coin haut gauche, au format de l'image. */
export function overlayImage(m: Montage, i: number, asset: string, iw: number, ih: number): Action | null {
  const a = overlaySource(m, i, [...FULL], iw, ih);
  return a && a.type === "updateItem" ? { ...a, patch: { ...a.patch, asset } } : null;
}

/** Fondu d'une incrustation (s), borné à 0–3, au dixième. */
export const overlayFade = (i: number, fade: number): Action =>
  ({ type: "updateItem", key: "overlays", index: i, patch: { fade: Math.round(clamp(fade, 0, 3) * 10) / 10 } });

// ---- gestes : destinations ----

/** Lignes d'aimantation : bords et centre de la sortie, bords des autres zones. */
function snapLines(others: number[][]): { xs: number[]; ys: number[] } {
  const xs = [0, OUT_W / 2, OUT_W], ys = [0, OUT_H / 2, OUT_H];
  for (const [x, y, w, h] of others) { xs.push(x, x + w); ys.push(y, y + h); }
  return { xs, ys };
}

/** Plus petit décalage (≤ SNAP) qui pose un des `edges` sur une des `lines`. */
function snapDelta(edges: number[], lines: number[]): { d: number; at: number | null } {
  let best: { d: number; at: number | null } = { d: 0, at: null };
  for (const e of edges) for (const l of lines) {
    const d = l - e;
    if (Math.abs(d) <= SNAP && (best.at === null || Math.abs(d) < Math.abs(best.d))) best = { d, at: l };
  }
  return best;
}

/** Destination déplacée de (dx, dy), aimantée (bords, centre, autres zones) et gardée dans la sortie. */
export function moveDst([x, y, w, h]: number[], dx: number, dy: number, others: number[][] | null): { dst: number[]; guides: Guides } {
  let nx = x + dx, ny = y + dy;
  const guides: Guides = { x: null, y: null };
  if (others) {
    const { xs, ys } = snapLines(others);
    const sx = snapDelta([nx, nx + w / 2, nx + w], xs), sy = snapDelta([ny, ny + h / 2, ny + h], ys);
    nx += sx.d; ny += sy.d; guides.x = sx.at; guides.y = sy.at;
  }
  return { dst: [Math.round(clamp(nx, 0, OUT_W - w)), Math.round(clamp(ny, 0, OUT_H - h)), w, h], guides };
}

/** Destination redimensionnée par le coin `corner` ([0|1, 0|1] : gauche/droite, haut/bas) tiré en `pt` ; le coin
 *  opposé reste en place. Format gardé, sauf `free` (Maj) ; au moins 16 px, dans la sortie. */
export function resizeDst([x, y, w, h]: number[], corner: readonly [number, number], pt: [number, number], free: boolean,
                          others: number[][] | null): { dst: number[]; guides: Guides } {
  const [hx, hy] = corner;
  const ax = hx ? x : x + w, ay = hy ? y : y + h;
  let [px, py] = pt;
  const guides: Guides = { x: null, y: null };
  if (others) {
    const { xs, ys } = snapLines(others);
    const sx = snapDelta([px], xs), sy = snapDelta([py], ys);
    px += sx.d; py += sy.d; guides.x = sx.at; guides.y = sy.at;
  }
  const maxW = hx ? OUT_W - ax : ax, maxH = hy ? OUT_H - ay : ay;
  const rawW = hx ? px - ax : ax - px, rawH = hy ? py - ay : ay - py;
  let nw: number, nh: number;
  if (free) {
    nw = Math.round(clamp(rawW, MIN_ZONE, maxW)); nh = Math.round(clamp(rawH, MIN_ZONE, maxH));
  } else {
    const a = w / h;
    nw = Math.max(rawW, rawH * a);
    nw = Math.max(Math.min(nw, maxW, maxH * a), MIN_ZONE, MIN_ZONE * a);
    nw = Math.round(Math.min(nw, maxW));
    nh = Math.round(Math.min(nw / a, maxH));
    if (guides.x !== null && guides.y !== null) guides.y = null;   // format gardé : un seul bord aimanté compte
  }
  return { dst: [hx ? ax : ax - nw, hy ? ay : ay - nh, nw, nh], guides };
}

/** Limites entre deux zones empilées (toute la largeur, le bas de l'une = le haut de l'autre) : [haut, bas, y]. */
export function stackedPairs(dsts: number[][]): [number, number, number][] {
  const out: [number, number, number][] = [];
  dsts.forEach((a, i) => dsts.forEach((b, j) => {
    if (i !== j && a[0] === 0 && a[2] === OUT_W && b[0] === 0 && b[2] === OUT_W && a[1] + a[3] === b[1]) out.push([i, j, b[1]]);
  }));
  return out;
}

/** Limite entre les zones `top` et `bottom` glissée à `y` (aimantée au milieu de la sortie) : les deux changent. */
export function boundaryAction(data: EditorData, m: Montage, c: Composed, top: number, bottom: number, y: number): Action | null {
  return zonesAction(data, m, c, (slots) => {
    const a = slots[top], b = slots[bottom];
    if (!a || !b) return null;
    const end = b.dst[1] + b.dst[3];
    let ny = Math.abs(y - OUT_H / 2) <= SNAP ? OUT_H / 2 : y;
    ny = Math.round(clamp(ny, a.dst[1] + MIN_ZONE, end - MIN_ZONE));
    return slots.map((z, k) => k === top ? { ...z, dst: [z.dst[0], z.dst[1], z.dst[2], ny - z.dst[1]] }
      : k === bottom ? { ...z, dst: [z.dst[0], ny, z.dst[2], end - ny] } : z);
  });
}

// ---- gestes : sources ----

/** Source (px) déplacée de (dx, dy) px de sortie dans une destination de largeur `dw`, ou zoomée (`zoom` > 1 : plus
 *  près), bornée à l'image ; normalisée. */
export function shiftSrc([x, y, w, h]: number[], dw: number, dx: number, dy: number, zoom: number, sw: number, sh: number): number[] {
  if (zoom !== 1) {
    const cx = x + w / 2, cy = y + h / 2;
    let nw = clamp(w / zoom, MIN_ZONE, sw), nh = nw * h / w;
    if (nh > sh) { nh = sh; nw = nh * w / h; }
    x = cx - nw / 2; y = cy - nh / 2; w = nw; h = nh;
  }
  const k = w / dw;   // px source par px de sortie
  return toNorm([clamp(x - dx * k, 0, Math.max(0, sw - w)), clamp(y - dy * k, 0, Math.max(0, sh - h)), w, h], sw, sh);
}

/** Zone glissée ou zoomée dans son cadre : sa source devient fixe. */
export function zonePan(data: EditorData, m: Montage, c: Composed, i: number, dx: number, dy: number, zoom = 1): Action | null {
  const p = c.scene.placements[i];
  if (!p) return null;
  return zoneSource(data, m, c, i, shiftSrc(p.src, p.dst[2], dx, dy, zoom, data.video.width, data.video.height));
}

/** Incrustation zoomée dans son cadre ; incrustation d'image : `size` = taille de l'image (inconnue : rien). */
export function overlayZoom(data: EditorData, m: Montage, i: number, zoom: number, size?: number[] | null): Action | null {
  const o = m.overlays?.[i];
  if (!o || (o.asset && !size)) return null;
  const [sw, sh] = o.asset ? size! : [data.video.width, data.video.height];
  const [x, y, w, h] = o.src ?? FULL;
  const src = shiftSrc([x * sw, y * sh, w * sw, h * sh], o.dst[2], 0, 0, zoom, sw, sh);
  return { type: "updateItem", key: "overlays", index: i, patch: { src } };
}
