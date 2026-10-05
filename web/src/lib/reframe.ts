// Recadrage et mise en page depuis l'aperçu : segment visé, mise en page de plusieurs segments d'un coup,
// réglages tirés des cadres déplacés dans la fenêtre de recadrage.
import type { Composed } from "./compose";
import { canStack } from "./panels";
import type { Selection } from "./timeline";
import type { EditorData, FramingSegment, Layout, Montage } from "./types";

const r3 = (v: number) => Math.round(v * 1000) / 1000;
const r4 = (v: number) => Math.round(Math.min(Math.max(v, 0), 1) * 10000) / 10000;   // normalisé, borné à [0, 1]

/** Écran partagé là où une seule personne est suivie : moitiés gauche et droite de l'image. */
export const DEFAULT_PANELS = [[0.25, 0.5, 0.5], [0.75, 0.5, 0.5]];

/** Segment visé : `index` dans le montage (null : à créer). */
export interface Target { index: number | null; seg: FramingSegment }

/** Bornes du plan automatique qui contient l'instant `t`. */
function shotSpan(data: EditorData, t: number): [number, number] | null {
  const plan = data.plan;
  if (!plan) return null;
  const sh = plan.shots.find((s) => t < plan.start + s.b / plan.fps) ?? plan.shots[plan.shots.length - 1];
  return sh ? [plan.start + sh.a / plan.fps, plan.start + sh.b / plan.fps] : null;
}

/** Intervalles de [lo, hi] que ne couvre aucun segment du montage. */
export function freeGaps(lo: number, hi: number, framing: FramingSegment[]): { start: number; end: number }[] {
  const out: { start: number; end: number }[] = [];
  let cur = lo;
  for (const s of [...framing.filter((g) => g.end > lo && g.start < hi).sort((a, b) => a.start - b.start), { start: hi, end: hi }]) {
    if (Math.min(s.start, hi) - cur > 0.01) out.push({ start: r3(cur), end: r3(Math.min(s.start, hi)) });
    cur = Math.max(cur, s.end);
  }
  return out;
}

/** Segment sous l'instant `t` : celui du montage, sinon le morceau libre du plan automatique qui contient `t`. */
export function segmentAt(data: EditorData, m: Montage, t: number): Target | null {
  const index = m.framing.findIndex((s) => s.start - 1e-6 <= t && t < s.end - 1e-6);
  if (index >= 0) return { index, seg: m.framing[index] };
  const span = shotSpan(data, t);
  if (!span) return null;
  const gap = freeGaps(span[0], span[1], m.framing).find((g) => g.start - 1e-6 <= t && t < g.end + 1e-6);
  return gap ? { index: null, seg: gap } : null;
}

/** Segments visés par la sélection de la timeline (segments retouchés et plans automatiques, chacun pour sa partie
 *  pas encore retouchée), sinon celui sous la tête de lecture. */
export function targetsFor(data: EditorData, m: Montage, sel: Selection, t: number): Target[] {
  const ids = sel?.track === "framing" ? sel.ids : [];
  const out: Target[] = [];
  for (const id of ids) {
    if (id.startsWith("seg-")) {
      const index = Number(id.slice(4));
      if (m.framing[index]) out.push({ index, seg: m.framing[index] });
    } else if (id.startsWith("auto-") && data.plan) {
      const sh = data.plan.shots[Number(id.slice(5))];
      if (!sh) continue;
      const p = data.plan;
      for (const g of freeGaps(p.start + sh.a / p.fps, p.start + sh.b / p.fps, m.framing)) out.push({ index: null, seg: g });
    }
  }
  if (out.length) return out;
  const one = segmentAt(data, m, t);
  return one ? [one] : [];
}

/** Le segment avec cette mise en page ; l'écran partagé sans deux personnes suivies prend des cadres par défaut. */
export function withLayout(data: EditorData, seg: FramingSegment, layout: Layout | null): FramingSegment {
  const out = { ...seg, layout };
  if (layout === "STACK" && !seg.panels && !canStack(seg.start, seg.end, data.stack_spans)) out.panels = DEFAULT_PANELS;
  return out;
}

/** Cadrage du montage après avoir appliqué `fn` à chaque segment visé (créé s'il n'existe pas encore). */
export function updateTargets(m: Montage, targets: Target[], fn: (seg: FramingSegment) => FramingSegment): Montage["framing"] {
  const framing = [...m.framing];
  for (const t of targets) if (t.index !== null) framing[t.index] = fn(framing[t.index]);
  for (const t of targets) if (t.index === null) framing.push(fn(t.seg));
  return framing.sort((a, b) => a.start - b.start);
}

/** Plein cadre : une personne (gauche ou droite) et deux personnes se règlent pareil, au recadrage. */
export function sameLayout(l: Layout | null): Layout | null {
  return l === "S1" || l === "DUO" ? "S0" : l;
}

/** Mise en page commune aux segments visés (undefined : différentes). */
export function commonLayout(targets: Target[]): Layout | null | undefined {
  const all = targets.map((t) => sameLayout(t.seg.layout ?? null));
  return all.every((l) => l === all[0]) ? all[0] : undefined;
}

/** Réglages du segment qui donnent ces cadres source (ceux de `c.src`, déplacés ou redimensionnés). */
export function fieldsFromRects(c: Composed, rects: number[][], w: number, h: number): Partial<FramingSegment> {
  if (c.mode === "single") {
    const [x, y, cw, ch] = rects[0];
    return { x: r4((x + cw / 2) / w), y: r4((y + ch / 2) / h), zoom: Math.max(2, Math.min(h, Math.round(ch / 2) * 2)) };
  }
  if (c.mode === "stack")
    return { panels: rects.map(([x, y, pw, ph]) => [r4((x + pw / 2) / w), r4((y + ph / 2) / h), Math.max(0.01, r4(pw / w))]) };
  if (c.mode === "game") { const [x, , cw] = rects[0]; return { x: r4((x + cw / 2) / w) }; }
  if (c.mode === "camsplit") { const [x, , gw] = rects[1]; return { x: r4((x + gw / 2) / w) }; }
  return {};
}

/** Recadrage manuel retiré : le segment garde sa mise en page, cadres automatiques. */
export function clearReframe(seg: FramingSegment): FramingSegment {
  const out = { ...seg };
  delete out.x; delete out.y; delete out.zoom; delete out.panels;
  return out;
}
