// Édition directe sur l'aperçu : éléments sous la souris, glisser (aimantation, bornes), décalage immédiat de l'ASS
// pendant le geste, et retouche du montage au lâcher. Coordonnées en pixels de sortie (1080 × 1920).
import type { Composed } from "./compose";
import { activeOverlays, OUT_H, OUT_W } from "./compose";
import type { Action } from "./montage";
import { styleValue, titleBar } from "./panels";
import { effectiveLayout, templateConfig } from "./layout";
import { fieldsFromRects, updateTargets, type Target } from "./reframe";
import type { EditorData, Montage, ZoneRole } from "./types";

/** Contours renvoyés par l'aperçu du serveur (`build_ass`), temps du clip rendu (passages coupés retirés). */
export interface Boxes {
  title?: { box: number[]; band: number };
  subs?: { start: number; end: number; w: number; h: number; x?: number; y: number; words: (number | null)[] }[];
  /** `y` : hauteur affichée (écartée d'une autre bande au même moment) ; `req_y` : celle du montage. */
  bands?: { i?: number; box: number[]; start: number; end: number; y?: number; req_y?: number }[];
}

/** `zone<i>` : zone i de la mise en page de l'image ; `overlay<i>` : incrustation i du montage. */
export type ElementId = "title" | "subs" | `band${number}` | `zone${number}` | `overlay${number}`;
export type Rect = [number, number, number, number];   // gauche, haut, droite, bas
/** `ghost` : sous-titres qui ne s'affichent pas à cet instant (entre deux phrases), montrés en pointillé. */
export interface StageElement { id: ElementId; rect: Rect; kind: "text" | "zone" | "overlay"; ghost?: boolean; role?: ZoneRole }

export const SNAP = 16;              // aimantation au centre horizontal (px de sortie)
export const CENTER = OUT_W / 2;
export const SIZE_LIMITS = { title: [20, 200], subs: [20, 300], band: [12, 300] } as const;
const DEFAULTS = { x: 540, y: 1380, size: 80, titleSize: 72, marginV: 220, boxPadding: 16 };

const num = (v: unknown, d: number) => (typeof v === "number" && Number.isFinite(v) ? v : d);
const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), hi);

export const bandIndex = (id: ElementId) => (id.startsWith("band") ? Number(id.slice(4)) : -1);
export const elementKind = (id: ElementId): StageElement["kind"] =>
  id.startsWith("zone") ? "zone" : id.startsWith("overlay") ? "overlay" : "text";

/** Retirer un élément : titre et sous-titres masqués (une puce les remet), bandeau ou incrustation supprimés (les
 *  zones se retirent avec la mise en page : zoneRemove). */
export function removeElement(id: ElementId): Action | null {
  if (id === "title") return { type: "setTitle", patch: { enabled: false } };
  if (id === "subs") return { type: "setStyle", field: "subtitles", value: false };
  if (id.startsWith("overlay")) return { type: "removeItem", key: "overlays", index: Number(id.slice(7)) };
  const i = bandIndex(id);
  return i >= 0 ? { type: "removeItem", key: "bands", index: i } : null;
}
/** Nom des lignes de l'ASS d'un élément texte (champ Name). */
export const assName = (id: ElementId) => (id === "subs" ? "sub" : id);

/** Groupe de sous-titres affiché à l'instant `t` (temps du clip rendu), sinon le plus proche : les sous-titres
 *  restent attrapables entre deux phrases. */
export function subAt(boxes: Boxes, t: number) {
  const subs = boxes.subs ?? [];
  if (!subs.length) return null;
  return subs.find((g) => g.start <= t && t < g.end)
    ?? subs.reduce((a, b) => (Math.min(Math.abs(a.start - t), Math.abs(a.end - t))
      <= Math.min(Math.abs(b.start - t), Math.abs(b.end - t)) ? a : b));
}

/** Éléments sélectionnables à l'instant `t`, du dessus vers le dessous (textes, incrustations actives, puis zones de
 *  la mise en page, la dernière devant). */
export function elementsAt(data: EditorData, m: Montage, boxes: Boxes | null, t: number,
                           composed: Composed | null): StageElement[] {
  const out: StageElement[] = [];
  if (boxes) {
    // `i` : indice de la bande dans le montage (une bande entièrement coupée n'a pas de contour)
    (boxes.bands ?? []).forEach((b, k) => {
      if (b.start <= t && t < b.end) out.push({ id: `band${b.i ?? k}`, rect: b.box as Rect, kind: "text" });
    });
    if (boxes.title) out.push({ id: "title", rect: boxes.title.box as Rect, kind: "text" });
    const g = subAt(boxes, t);
    if (g) {
      // centre du rendu (celui de l'ASS affiché), sinon celui du montage
      const x = g.x ?? num(styleValue(data, m, "x"), DEFAULTS.x);
      out.push({ id: "subs", rect: [x - g.w / 2, g.y - g.h / 2, x + g.w / 2, g.y + g.h / 2], kind: "text",
                 ghost: !(g.start <= t && t < g.end) });
    }
  }
  if (composed) {
    for (const { o, i } of activeOverlays(m, composed.t).reverse()) {
      const [x, y, w, h] = o.dst;
      out.push({ id: `overlay${i}`, rect: [x, y, x + w, y + h], kind: "overlay" });
    }
    const zones = composed.scene.placements.map((p, i): StageElement => {
      const [x, y, w, h] = p.dst;
      return { id: `zone${i}`, rect: [x, y, x + w, y + h], kind: "zone", role: p.role };
    });
    out.push(...zones.reverse());
  }
  return out;
}

/** Premier élément sous le point (px de sortie). */
export function hit(elements: StageElement[], x: number, y: number, pad = 8): StageElement | null {
  return elements.find((e) => {
    const p = e.kind === "text" ? pad : 0;   // zones : au pixel près (elles se touchent)
    return x >= e.rect[0] - p && x <= e.rect[2] + p && y >= e.rect[1] - p && y <= e.rect[3] + p;
  }) ?? null;
}

/** Déplacement d'un contour : aimanté au centre horizontal (guide), gardé dans l'image. `lockX` : bandeau pleine
 *  largeur, il ne bouge que verticalement. */
export function moveRect(rect: Rect, dx: number, dy: number, lockX = false): { dx: number; dy: number; snapped: boolean } {
  const w = rect[2] - rect[0], h = rect[3] - rect[1];
  if (lockX) dx = 0;
  let cx = (rect[0] + rect[2]) / 2 + dx;
  let snapped = false;
  if (!lockX && Math.abs(cx - CENTER) <= SNAP) { cx = CENTER; snapped = true; }
  cx = w >= OUT_W ? CENTER : clamp(cx, w / 2, OUT_W - w / 2);
  const top = clamp(rect[1] + dy, 0, Math.max(0, OUT_H - h));
  return { dx: Math.round(cx - (rect[0] + rect[2]) / 2), dy: Math.round(top - rect[1]), snapped: snapped || lockX };
}

/** Échelle d'un redimensionnement par une poignée d'angle : distance au centre, avant et après. */
export function resizeScale(rect: Rect, from: [number, number], to: [number, number]): number {
  const cx = (rect[0] + rect[2]) / 2, cy = (rect[1] + rect[3]) / 2;
  const d0 = Math.hypot(from[0] - cx, from[1] - cy), d1 = Math.hypot(to[0] - cx, to[1] - cy);
  return d0 < 4 ? 1 : clamp(d1 / d0, 0.2, 5);
}

/** ASS dont les lignes nommées `name` sont décalées de (dx, dy) et mises à l'échelle `scale` : mouvement immédiat
 *  pendant le geste, avant que le serveur ne recalcule l'ASS. Le rectangle d'un bandeau pleine largeur ne bouge
 *  que verticalement et garde sa taille. */
export function shiftAss(ass: string, name: string, dx: number, dy: number, scale = 1): string {
  const pct = Math.round(scale * 100);
  return ass.split("\n").map((line) => {
    if (!line.startsWith("Dialogue:")) return line;
    const fields = line.split(",");
    if (fields[4] !== name) return line;
    const drawing = line.includes("\\p1");
    const ddx = drawing ? 0 : dx;
    let out = line.replace(/\\pos\((-?[\d.]+),(-?[\d.]+)\)/g,
      (_s, x: string, y: string) => `\\pos(${Math.round(Number(x) + ddx)},${Math.round(Number(y) + dy)})`);
    if (pct !== 100 && !drawing) {
      const s = `\\fscx${pct}\\fscy${pct}`;
      // après \pos, et après chaque \r (le mot mis en valeur remet le style à 100 %)
      out = out.replace(/\\pos\(([^)]*)\)/, (p) => `${p}${s}`).replace(/\\r(?=[\\}])/g, `\\r${s}`);
    }
    return out;
  }).join("\n");
}

const titleOverride = (m: Montage) => ({ ...((m.style.overrides.title_bar ?? {}) as Record<string, unknown>) });
const setTitleBar = (m: Montage, patch: Record<string, unknown>): Action => {
  const next = { ...titleOverride(m), ...patch };
  for (const [k, v] of Object.entries(next)) if (v === undefined) delete next[k];
  return Object.keys(next).length ? { type: "setStyle", field: "title_bar", value: next } : { type: "resetStyle", field: "title_bar" };
};

/** Contour de la bande d'indice `i` du montage. */
const bandBox = (boxes: Boxes, i: number) => (boxes.bands ?? []).find((b, k) => (b.i ?? k) === i);

/** Retouche du montage pour un élément texte déplacé de (dx, dy) et mis à l'échelle `scale`. */
export function textEdit(data: EditorData, m: Montage, boxes: Boxes, id: ElementId, dx: number, dy: number,
                         scale = 1): Action | null {
  const actions: Action[] = [];
  if (id === "title" && boxes.title) {
    const tb = titleBar(data, m), own = titleOverride(m);
    const pad = num(tb.box_padding, DEFAULTS.boxPadding);
    const [x0, y0, x1] = boxes.title.box;
    const patch: Record<string, unknown> = {};
    // positions de départ : celles du montage quand il les fixe (des retouches successives s'additionnent même
    // avant que le serveur ait renvoyé les nouveaux contours), sinon celles du rendu
    if (dx) {
      const cx = Math.round((typeof own.x === "number" ? own.x : (x0 + x1) / 2) + dx);
      patch.x = cx === CENTER ? undefined : cx;
    }
    const lay = effectiveLayout(data, m);
    if (dy && lay.kind === "camsplit") {
      // webcam + jeu : le titre est rangé sous la webcam ; sa hauteur se règle par l'écart au haut de la zone jeu
      const cs = (templateConfig(data, m).camsplit ?? {}) as { title_gap?: number };
      const cur = (m.style.overrides.camsplit ?? {}) as Record<string, unknown>;
      const gap = typeof cur.title_gap === "number" ? cur.title_gap : num(cs.title_gap, y0 + pad - lay.camH);
      actions.push({ type: "setStyle", field: "camsplit", value: { ...cur, title_gap: Math.round(clamp(gap + dy, -lay.camH, OUT_H)) } });
    } else if (dy) {
      // un titre glissé verticalement quitte la bande floue : il est posé sur l'image, à sa nouvelle hauteur
      const top = typeof own.margin_v === "number" && !boxes.title.band ? own.margin_v : y0 + pad;
      patch.margin_v = Math.max(0, Math.round(top + dy));
      if (boxes.title.band) patch.avoid_faces = false;
    }
    if (scale !== 1) patch.size = Math.round(clamp(num(tb.size, DEFAULTS.titleSize) * scale, ...SIZE_LIMITS.title));
    if (Object.keys(patch).length) actions.push(setTitleBar(m, patch));
  } else if (id === "subs") {
    if (dx) {
      const x = Math.round(num(styleValue(data, m, "x"), DEFAULTS.x) + dx);
      actions.push(x === CENTER ? { type: "resetStyle", field: "x" } : { type: "setStyle", field: "x", value: x });
    }
    if (dy) actions.push({ type: "setStyle", field: "y", value: Math.round(clamp(num(styleValue(data, m, "y"), DEFAULTS.y) + dy, 0, OUT_H)) });
    if (scale !== 1)
      actions.push({ type: "setStyle", field: "size", value: Math.round(clamp(num(styleValue(data, m, "size"), DEFAULTS.size) * scale, ...SIZE_LIMITS.subs)) });
  } else {
    const i = bandIndex(id), b = m.bands[i];
    if (!b) return null;
    const patch: Partial<Montage["bands"][number]> = {};
    // départ : la hauteur affichée si la bande a été écartée d'une autre (contours à jour pour ce montage),
    // sinon celle du montage
    const shown = bandBox(boxes, i);
    const baseY = shown?.y != null && shown.req_y === b.y ? shown.y : b.y;
    if (dy) patch.y = Math.round(clamp(baseY + dy, 0, OUT_H));
    if (dx && !b.full_width) {
      const box = bandBox(boxes, i)?.box;
      const cx = Math.round((b.x ?? (box ? (box[0] + box[2]) / 2 : CENTER)) + dx);
      patch.x = cx === CENTER ? undefined : cx;
    }
    if (scale !== 1) patch.size = Math.round(clamp(b.size * scale, ...SIZE_LIMITS.band));
    if (!Object.keys(patch).length) return null;
    actions.push({ type: "updateItem", key: "bands", index: i, patch });
  }
  if (!actions.length) return null;
  return actions.length === 1 ? actions[0] : { type: "batch", actions };
}

/** Taille du texte d'un élément, augmentée ou réduite d'un cran (barre flottante). */
export function bumpSize(data: EditorData, m: Montage, id: ElementId, factor: number): Action | null {
  if (id === "title") {
    const size = num(titleBar(data, m).size, DEFAULTS.titleSize);
    return setTitleBar(m, { size: Math.round(clamp(size * factor, ...SIZE_LIMITS.title)) });
  }
  if (id === "subs")
    return { type: "setStyle", field: "size", value: Math.round(clamp(num(styleValue(data, m, "size"), DEFAULTS.size) * factor, ...SIZE_LIMITS.subs)) };
  const i = bandIndex(id), b = m.bands[i];
  return b ? { type: "updateItem", key: "bands", index: i, patch: { size: Math.round(clamp(b.size * factor, ...SIZE_LIMITS.band)) } } : null;
}

/** Recentre horizontalement un élément texte. */
export function centerAction(m: Montage, id: ElementId): Action | null {
  if (id === "title") return setTitleBar(m, { x: undefined });
  if (id === "subs") return { type: "resetStyle", field: "x" };
  const i = bandIndex(id);
  return m.bands[i] ? { type: "updateItem", key: "bands", index: i, patch: { x: undefined } } : null;
}

/** Retouche d'un champ du titre (police, couleurs, bande floue…). */
export const titleField = (m: Montage, field: string, value: unknown): Action => setTitleBar(m, { [field]: value });

/** Limite webcam / jeu glissée : hauteur de la zone webcam (cam_h), bornée comme le modèle (200–1200). */
export function camHeight(m: Montage, camH: number): Action {
  const cur = (m.style.overrides.camsplit ?? {}) as Record<string, unknown>;
  return { type: "setStyle", field: "camsplit", value: { ...cur, cam_h: Math.round(clamp(camH, 200, 1200) / 2) * 2 } };
}

/** Image déplacée dans son cadre (dx, dy en px de sortie) ou zoomée (`zoom` > 1 : plus près), pour le segment
 *  de cadrage visé ; null si la mise en page ne se règle pas ainsi (capture). */
export function imageEdit(data: EditorData, m: Montage, c: Composed, target: Target, panel: number,
                          dx: number, dy: number, zoom = 1): Montage["framing"] | null {
  const w = data.video.width, h = data.video.height;
  if (c.mode === "fit") return null;
  const rects = c.src.map((r) => [...r]);
  const j = c.mode === "camsplit" ? 1 : c.mode === "stack" ? panel : 0;
  const r = rects[j];
  if (!r) return null;
  const area = c.mode === "camsplit" ? [0, 0, OUT_W, OUT_H - c.cam!.camH] : c.comp.panels[Math.min(panel, c.comp.panels.length - 1)];
  const k = r[2] / area[2];   // px source par px de sortie
  if (zoom !== 1 && (c.mode === "single" || c.mode === "stack")) {
    const cx = r[0] + r[2] / 2, cy = r[1] + r[3] / 2;
    const nw = clamp(r[2] / zoom, 16, w), nh = nw * r[3] / r[2];
    if (nh > h) return null;
    r[0] = cx - nw / 2; r[1] = cy - nh / 2; r[2] = nw; r[3] = nh;
  }
  r[0] = clamp(r[0] - dx * k, 0, Math.max(0, w - r[2]));
  if (c.mode === "single" || c.mode === "stack") r[1] = clamp(r[1] - dy * k, 0, Math.max(0, h - r[3]));
  const fields = fieldsFromRects(c, rects, w, h);
  return updateTargets(m, [target], (seg) => ({ ...seg, ...fields }));
}
