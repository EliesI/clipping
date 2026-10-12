import type { Action } from "./montage";
import { keptDuration, mergeCuts } from "./cuts";
import type { EditorData, FramingSegment, Montage, Plan } from "./types";

export type Track = "clip" | "cuts" | "framing" | "words" | "bands" | "overlays" | "broll" | "music";
/** `label` : texte du montage (mot, bande, fichier) affiché tel quel ; `labelKey` : libellé de l'interface à traduire
 * (bornes du clip, type de cadrage). */
export interface TrackItem { track: Track; id: string; start: number; end: number; label: string;
  labelKey?: string; resizable: boolean; kind?: string; edited?: boolean;
  /** Poignées absentes (morceau intérieur du clip coupé : seuls ses bords extérieurs se tirent). */
  noStart?: boolean; noEnd?: boolean; }

/** Bornes des morceaux du clip, coupé par les points de la touche C (ceux qui tombent dans le clip). */
export function clipPieces(m: Pick<Montage, "trim" | "splits">): [number, number][] {
  const pts = [...new Set((m.splits ?? []).filter((t) => t > m.trim.start + 0.05 && t < m.trim.end - 0.05))].sort((a, b) => a - b);
  const bounds = [m.trim.start, ...pts, m.trim.end];
  return bounds.slice(1).map((e, k) => [bounds[k], e]);
}
/** Pistes dans l'ordre d'affichage (libellés : `editor.tracks.<piste>`). */
export const TRACKS: Track[] = ["clip", "cuts", "framing", "words", "bands", "overlays", "broll", "music"];
const LAYOUTS = new Set(["S0", "S1", "DUO", "STACK", "FIT", "GAME"]);
const layoutKey = (layout: string | null | undefined) =>
  `editor.layouts.${!layout ? "auto" : LAYOUTS.has(layout) ? layout : "mixed"}`;

export function viewRange(data: EditorData, m: Montage): [number, number] {
  return [Math.max(0, Math.min(data.clip.start, m.trim.start) - 30), Math.min(data.video.duration, Math.max(data.clip.end, m.trim.end) + 30)];
}

export const toPx = (t: number, view: [number, number], pxPerSec: number) => (t - view[0]) * pxPerSec;
export const toTime = (px: number, view: [number, number], pxPerSec: number) => view[0] + px / pxPerSec;

export function buildItems(data: EditorData, m: Montage): TrackItem[] {
  const pieces = clipPieces(m);
  const items: TrackItem[] = pieces.length === 1
    ? [{ track: "clip", id: "clip", start: m.trim.start, end: m.trim.end, label: "", labelKey: "editor.tracks.clip", resizable: true }]
    : pieces.map(([a, b], k) => ({ track: "clip" as const, id: `clip-${k}`, start: a, end: b, label: "", labelKey: "editor.tracks.clip",
        resizable: true, kind: "piece", noStart: k > 0, noEnd: k < pieces.length - 1 }));
  (m.cuts ?? []).forEach((c, i) => items.push({ track: "cuts", id: String(i), start: c.start, end: c.end, label: "",
    labelKey: "editor.timeline.cutItem", resizable: true }));
  const plan = data.plan;
  if (plan) plan.shots.forEach((sh, i) => {
    const kinds = [...new Set(sh.layout)];
    items.push({ track: "framing", id: `auto-${i}`, start: plan.start + sh.a / plan.fps, end: plan.start + sh.b / plan.fps,
      label: "", labelKey: layoutKey(kinds.length === 1 ? kinds[0] : "mixed"), resizable: false, kind: "auto" });
  });
  m.framing.forEach((s, i) => items.push({ track: "framing", id: `seg-${i}`, start: s.start, end: s.end,
    label: "", labelKey: layoutKey(s.layout), resizable: true, edited: true }));
  // les mots sont chargés avec une marge autour de la vue : ceux qui en dépassent ne seraient pas atteignables
  const view = viewRange(data, m);
  data.words.forEach((w, i) => {
    const index = data.word_offset + i, e = m.words[String(index)] ?? {};
    const start = e.start ?? w.s, end = e.end ?? w.e;
    if (start < view[0] || end > view[1]) return;
    items.push({ track: "words", id: String(index), start, end, label: (e.text ?? w.w).trim(),
      resizable: true, kind: e.hidden ? "hidden" : undefined, edited: Object.keys(e).length > 0 || undefined });
  });
  for (const key of ["bands", "broll", "music"] as const)
    m[key].forEach((it, i) => items.push({ track: key, id: String(i), start: it.start, end: it.end,
      label: "text" in it ? it.text : it.asset, resizable: true }));
  // incrustation d'une image importée : le nom du fichier
  (m.overlays ?? []).forEach((o, i) => items.push({ track: "overlays", id: String(i), start: o.start, end: o.end,
    label: o.asset ?? "", labelKey: o.asset ? undefined : "editor.timeline.overlayItem", resizable: true }));
  return items;
}

/** Plage permise et durée [min, max] d'un élément glissé. */
export interface DragLimits { range: [number, number]; len: [number, number] }

const CLIP_PAD = 30, CLIP_LEN: [number, number] = [5, 180], MIN_LEN = 0.05;

/** Bornes d'un glisser, mêmes règles que le serveur : le clip reste à ± 30 s du clip d'origine et dure
 *  de 5 à 180 s ; un segment de cadrage reste entre ses voisins (pas de chevauchement, index stable). */
export function dragLimits(item: TrackItem, data: EditorData, m: Montage): DragLimits {
  const view = viewRange(data, m);
  const pad: [number, number] = [Math.max(0, data.clip.start - CLIP_PAD), Math.min(data.video.duration, data.clip.end + CLIP_PAD)];
  if (item.track === "clip" && item.id !== "clip")   // morceau du clip coupé : seul son bord extérieur bouge
    return { range: [item.noStart ? item.start : pad[0], item.noEnd ? item.end : pad[1]], len: [MIN_LEN, Infinity] };
  if (item.track === "clip") return { range: pad, len: CLIP_LEN };
  if (item.track === "cuts") {   // un passage coupé reste dans le clip, entre ses voisins
    const i = Number(item.id), cuts = m.cuts ?? [];
    return { range: [Math.max(m.trim.start, cuts[i - 1]?.end ?? -Infinity), Math.min(m.trim.end, cuts[i + 1]?.start ?? Infinity)],
      len: [MIN_LEN, Infinity] };
  }
  if (item.track === "framing" && item.id.startsWith("seg-")) {
    const i = Number(item.id.slice(4));
    return { range: [m.framing[i - 1]?.end ?? view[0], m.framing[i + 1]?.start ?? view[1]], len: [MIN_LEN, Infinity] };
  }
  return { range: view, len: [MIN_LEN, Infinity] };
}

export function dragResult(item: Pick<TrackItem, "start" | "end">, mode: "move" | "start" | "end", dt: number,
                           view: [number, number], len: [number, number] = [MIN_LEN, Infinity]): { start: number; end: number } {
  const size = item.end - item.start;
  if (mode === "move") {
    const start = Math.min(Math.max(item.start + dt, view[0]), view[1] - size);
    return { start: +start.toFixed(3), end: +(start + size).toFixed(3) };
  }
  if (mode === "start")
    return { start: +Math.min(Math.max(item.start + dt, view[0], item.end - len[1]), item.end - len[0]).toFixed(3), end: item.end };
  return { start: item.start, end: +Math.max(Math.min(item.end + dt, view[1], item.start + len[1]), item.start + len[0]).toFixed(3) };
}

/** Action du montage qui donne à `item` les bornes [start, end] ; aucune si elles n'ont pas changé
 *  ou si l'élément ne se déplace pas (plan automatique). */
export function dragAction(item: TrackItem, m: Montage, start: number, end: number): Action | null {
  if (start === item.start && end === item.end) return null;
  switch (item.track) {
    case "clip":
      if (item.id === "clip") return { type: "setTrim", start, end };
      // morceau : le premier règle le début du clip, le dernier sa fin
      if (!item.noStart && start !== item.start) return { type: "setTrim", start, end: m.trim.end };
      if (!item.noEnd && end !== item.end) return { type: "setTrim", start: m.trim.start, end };
      return null;
    case "framing": {
      if (!item.id.startsWith("seg-")) return null;
      const index = Number(item.id.slice(4));
      return { type: "upsertSegment", index, seg: { ...m.framing[index], start, end } };
    }
    case "words": return { type: "setWord", index: Number(item.id), edit: { ...(m.words[item.id] ?? {}), start, end } };
    default: return { type: "updateItem", key: item.track, index: Number(item.id), patch: { start, end } };
  }
}

/** Doigt sur la timeline : le glisser (bloc, tête de lecture) ne démarre qu'après un appui long immobile ; un
 *  déplacement avant laisse le défilement natif. */
export const LONG_PRESS_MS = 300, TOUCH_SLOP = 10;
export type TouchStep = "wait" | "scroll" | "drag";

/** Étape d'un appui tactile `elapsed` ms après le contact, le doigt ayant bougé de (dx, dy) px. */
export function touchStep(elapsed: number, dx: number, dy: number): TouchStep {
  if (Math.hypot(dx, dy) > TOUCH_SLOP) return "scroll";
  return elapsed >= LONG_PRESS_MS ? "drag" : "wait";
}

// ---- Sélection multiple, fusion et suppression (une sélection reste sur une seule piste) ----

/** `id` : élément principal (inspecteur) ; `ids` : les éléments sélectionnés de sa piste ; `groups` : sélection au
 *  lasso sur plusieurs pistes (éléments par piste, piste principale comprise). */
export type Selection = { track: Track; id: string; ids: string[]; groups?: Partial<Record<Track, string[]>> } | null;
export type SelectMode = "single" | "range" | "toggle";

const ofTrack = (items: TrackItem[], track: Track) =>
  items.filter((i) => i.track === track).sort((a, b) => a.start - b.start || a.id.localeCompare(b.id));

/** Clic simple, Maj+clic (plage depuis l'élément principal) ou Ctrl/Cmd+clic (ajout, retrait). */
export function selectItem(sel: Selection, item: TrackItem, mode: SelectMode, items: TrackItem[]): Selection {
  const single: Selection = { track: item.track, id: item.id, ids: [item.id] };
  if (mode === "single" || !sel || sel.track !== item.track) return single;
  if (mode === "toggle") {
    const ids = sel.ids.includes(item.id) ? sel.ids.filter((i) => i !== item.id) : [...sel.ids, item.id];
    if (!ids.length) return null;
    return { track: item.track, id: ids.includes(sel.id) ? sel.id : ids[0], ids };
  }
  const list = ofTrack(items, item.track).map((i) => i.id);
  const [a, b] = [list.indexOf(sel.id), list.indexOf(item.id)].sort((x, y) => x - y);
  return { track: item.track, id: sel.id, ids: list.slice(a, b + 1) };
}

/** Sélection au lasso (rectangle libre, sur plusieurs pistes) : `hits`, les blocs entièrement dans le rectangle ;
 *  avec `add` (Maj/Ctrl), ajoutés à la sélection. Piste principale : la première de la liste des pistes. */
export function boxSelect(hits: { track: Track; id: string }[], sel: Selection, add: boolean): Selection {
  const groups: Partial<Record<Track, string[]>> = {};
  if (add && sel) for (const t of TRACKS) { const ids = idsOf(sel, t); if (ids.length) groups[t] = [...ids]; }
  for (const h of hits) {
    if (h.track === "clip" && h.id === "clip") continue;   // le clip entier, jamais ; ses morceaux, oui
    const ids = (groups[h.track] ??= []);
    if (!ids.includes(h.id)) ids.push(h.id);
  }
  const track = TRACKS.find((t) => groups[t]?.length);
  if (!track) return add ? sel : null;
  const ids = groups[track]!;
  const multi = TRACKS.filter((t) => groups[t]?.length).length > 1;
  return { track, id: add && sel?.track === track ? sel.id : ids[0], ids, ...(multi ? { groups } : {}) };
}

/** Éléments sélectionnés d'une piste (sélection sur une ou plusieurs pistes). */
export function idsOf(sel: Selection, track: Track): string[] {
  if (!sel) return [];
  return sel.groups?.[track] ?? (sel.track === track ? sel.ids : []);
}

/** Nombre d'éléments sélectionnés, toutes pistes confondues. */
export function selCount(sel: Selection): number {
  return sel ? (sel.groups ? Object.values(sel.groups).reduce((n, ids) => n + (ids?.length ?? 0), 0) : sel.ids.length) : 0;
}

/** Clic sur le nom d'une piste : toute la piste. */
export function selectTrack(track: Track, items: TrackItem[]): Selection {
  const ids = ofTrack(items, track).map((i) => i.id);
  return ids.length ? { track, id: ids[0], ids } : null;
}

const GAP = 0.05;
/** Éléments triés par début : chacun commence avant la fin la plus lointaine déjà couverte (+ 0,05 s). */
const contiguous = (list: { start: number; end: number }[]) => {
  let reach = -Infinity;
  return list.every((it) => { const ok = reach === -Infinity || it.start - reach <= GAP; reach = Math.max(reach, it.end); return ok; });
};

/** Contexte de la fusion du cadrage : plages où l'écran partagé est possible ; jeu sur fond flou automatique
 *  (modèle camsplit sans webcam) : la fusion de plans auto ne recopie pas leur cadrage. */
export interface MergeCtx { stackSpans: [number, number][]; autoGame: boolean }

/** Fusion des éléments sélectionnés (≥ 2, contigus) en une seule action ; null si impossible (le montage obtenu
 *  doit rester valide pour check_montage). */
export function mergeSelection(sel: Selection, items: TrackItem[], m: Montage,
                               ctx: MergeCtx = { stackSpans: [], autoGame: false }): Action | null {
  if (!sel || sel.ids.length < 2 || sel.groups) return null;   // fusion : une seule piste
  const chosen = ofTrack(items, sel.track).filter((i) => sel.ids.includes(i.id));
  if (sel.track === "framing") {
    if (!contiguous(chosen)) return null;
    const lo = chosen[0].start, hi = Math.max(...chosen.map((i) => i.end));
    const segIdx = new Set(chosen.filter((i) => i.id.startsWith("seg-")).map((i) => Number(i.id.slice(4))));
    // un segment non sélectionné dans la plage fusionnée créerait un chevauchement
    if (m.framing.some((s, i) => !segIdx.has(i) && s.start < hi - 1e-6 && s.end > lo + 1e-6)) return null;
    const firstSeg = chosen.find((i) => i.id.startsWith("seg-"));
    const src = firstSeg ? m.framing[Number(firstSeg.id.slice(4))] : null;
    const autoLayout = chosen[0].labelKey?.split(".").pop();
    const merged: FramingSegment = { start: lo, end: hi,
      ...(src ? { ...(src.layout ? { layout: src.layout } : {}), ...(src.x != null ? { x: src.x } : {}),
                  ...(src.zoom != null ? { zoom: src.zoom } : {}),
                  ...(src.zones != null ? { zones: src.zones, background: src.background ?? null } : {}) }
              : !ctx.autoGame && LAYOUTS.has(autoLayout ?? "") ? { layout: autoLayout as FramingSegment["layout"] } : {}) };
    // écran partagé seulement là où deux personnes sont détectées (même règle que check_montage)
    if (merged.layout === "STACK" && !ctx.stackSpans.some(([a, b]) => a - 1e-6 <= lo && hi <= b + 1e-6)) return null;
    const framing = [...m.framing.filter((_, i) => !segIdx.has(i)), merged].sort((a, b) => a.start - b.start);
    return { type: "setFraming", framing };
  }
  if (sel.track === "words") {
    const idx = chosen.map((i) => Number(i.id)).sort((a, b) => a - b);
    if (!idx.every((v, i) => i === 0 || v === idx[i - 1] + 1)) return null;
    const group = Math.max(0, ...Object.values(m.words).map((e) => e.group ?? 0)) + 1;
    const words = { ...m.words };
    for (const k of idx) words[String(k)] = { ...(words[String(k)] ?? {}), group };
    return { type: "setWords", words };
  }
  if (sel.track === "bands") {
    if (!contiguous(chosen)) return null;
    const idx = new Set(chosen.map((i) => Number(i.id)));
    const first = m.bands[Number(chosen[0].id)];
    const band = { ...first, start: chosen[0].start, end: Math.max(...chosen.map((i) => i.end)) };
    const items2 = [...m.bands.filter((_, i) => !idx.has(i)), band].sort((a, b) => a.start - b.start);
    return { type: "setList", key: "bands", items: items2 };
  }
  return null;   // clip, B-roll, musique : rien à fusionner
}

/** Suppression des éléments sélectionnés en une seule action ; null si rien n'est supprimable (plans auto, clip). */
export function deleteSelection(sel: Selection, items: TrackItem[], m: Montage): Action | null {
  if (!sel) return null;
  if (sel.groups) {   // plusieurs pistes : chacune sa suppression, en une seule annulation
    const actions = TRACKS.map((t) => {
      const ids = idsOf(sel, t);
      return ids.length ? deleteSelection({ track: t, id: ids[0], ids }, items, m) : null;
    }).filter((a): a is Action => !!a);
    return actions.length > 1 ? { type: "batch", actions } : actions[0] ?? null;
  }
  if (sel.track === "clip") {   // morceaux du clip coupé : supprimés de la vidéo (cuts), au moins 5 s gardées
    const spans = clipPieces(m).filter((_, k) => sel.ids.includes(`clip-${k}`)).map(([start, end]) => ({ start, end }));
    if (!spans.length) return null;
    const cuts = mergeCuts(m, spans);
    return keptDuration({ trim: m.trim, cuts }) >= 5 ? { type: "setList", key: "cuts", items: cuts } as Action : null;
  }
  if (sel.track === "framing") {
    const idx = new Set(sel.ids.filter((i) => i.startsWith("seg-")).map((i) => Number(i.slice(4))));
    return idx.size ? { type: "setFraming", framing: m.framing.filter((_, i) => !idx.has(i)) } : null;
  }
  if (sel.track === "words") {
    const words = { ...m.words };
    for (const k of sel.ids) words[k] = { ...(words[k] ?? {}), hidden: true };
    return { type: "setWords", words };
  }
  if (sel.track === "bands" || sel.track === "broll" || sel.track === "music" || sel.track === "cuts" || sel.track === "overlays") {
    const idx = new Set(sel.ids.map(Number));
    return { type: "setList", key: sel.track, items: (m[sel.track] ?? []).filter((_, i) => !idx.has(i)) } as Action;
  }
  return null;
}

const SPLITTABLE: Track[] = ["clip", "framing", "bands", "overlays", "broll", "music"];
const MIN_PART = 0.05;

/** Couper à l'instant `t` (touche C) : les éléments sélectionnés qui le contiennent ; sans sélection, toutes les
 *  pistes (cadrage, bandeaux, incrustations, B-roll, musique). Une bande ou un fichier coupé donne deux éléments identiques, la
 *  seconde moitié reprenant le fichier là où la première s'arrête. Une seule annulation. */
export function splitAt(plan: Plan | null, m: Montage, sel: Selection, t: number): Action | null {
  const tracks = sel ? SPLITTABLE.filter((tr) => idsOf(sel, tr).length) : SPLITTABLE;
  const actions: Action[] = [];
  const inside = (it: { start: number; end: number }) => it.start + MIN_PART < t && t < it.end - MIN_PART;
  for (const tr of tracks) {
    const ids = sel ? new Set(idsOf(sel, tr)) : null;
    if (tr === "clip") {   // point de coupe du clip, dans le morceau choisi (ou n'importe où sans sélection)
      const pieces = clipPieces(m);
      const k = pieces.findIndex(([a, b]) => inside({ start: a, end: b }));
      if (k < 0 || (ids && !ids.has(pieces.length === 1 ? "clip" : `clip-${k}`))) continue;
      actions.push({ type: "setSplits", splits: [...(m.splits ?? []), Math.round(t * 1000) / 1000] });
      continue;
    }
    if (tr === "framing") {
      if (!plan) continue;
      if (ids) {   // le segment retouché ou le plan automatique choisi doit contenir l'instant
        const hit = [...ids].some((id) => {
          if (id.startsWith("seg-")) { const g = m.framing[Number(id.slice(4))]; return !!g && inside(g); }
          const sh = plan.shots[Number(id.slice(5))];
          return !!sh && inside({ start: plan.start + sh.a / plan.fps, end: plan.start + sh.b / plan.fps });
        });
        if (!hit) continue;
      }
      actions.push({ type: "split", at: t, plan });
      continue;
    }
    const key = tr as "bands" | "broll" | "music" | "overlays";
    const list = (m[key] ?? []) as { start: number; end: number; offset?: number }[];
    let changed = false;
    const next = list.flatMap((it, i) => {
      if ((ids && !ids.has(String(i))) || !inside(it)) return [it];
      changed = true;
      const at = Math.round(t * 1000) / 1000;
      const second = "offset" in it ? { ...it, start: at, offset: Math.round(((it.offset ?? 0) + at - it.start) * 1000) / 1000 }
        : { ...it, start: at };
      return [{ ...it, end: at }, second];
    });
    if (changed) actions.push({ type: "setList", key, items: next } as Action);
  }
  return actions.length > 1 ? { type: "batch", actions } : actions[0] ?? null;
}

// ---- Magnétisme, points de montage, repères ----

/** Points d'accroche : bords des blocs, cuts, coupes du clip, repères, tête de lecture (sans `except`). */
export function snapPoints(items: TrackItem[], m: Montage, time: number, except?: TrackItem): number[] {
  const pts = [time, m.trim.start, m.trim.end, ...(m.markers ?? []), ...(m.splits ?? [])];
  for (const it of items) if (it !== except && !(except && it.track === except.track && it.id === except.id)) pts.push(it.start, it.end);
  return pts;
}

/** Point d'accroche le plus proche de `t` à moins de `tol` secondes, sinon null. */
export function snapTo(t: number, pts: number[], tol: number): number | null {
  let best: number | null = null;
  for (const p of pts) if (Math.abs(p - t) <= tol && (best === null || Math.abs(p - t) < Math.abs(best - t))) best = p;
  return best;
}

/** Décalage à ajouter au glisser pour qu'un bord (ou, en déplacement, le bord le plus proche) touche un point
 *  d'accroche ; 0 si aucun n'est assez proche. */
export function snapShift(r: { start: number; end: number }, mode: "move" | "start" | "end", pts: number[], tol: number): number {
  const edges = mode === "start" ? [r.start] : mode === "end" ? [r.end] : [r.start, r.end];
  let best = 0, found = false;
  for (const e of edges) {
    const p = snapTo(e, pts, tol);
    if (p !== null && (!found || Math.abs(p - e) < Math.abs(best))) { best = p - e; found = true; }
  }
  return best;
}

/** Points de montage (flèches haut / bas) : bords des blocs, cuts, coupes, repères, bornes du clip. */
export function editPoints(items: TrackItem[], m: Montage): number[] {
  const pts = snapPoints(items, m, m.trim.start);
  return [...new Set(pts.map((p) => Math.round(p * 1000) / 1000))].sort((a, b) => a - b);
}

/** Point de montage suivant (dir = 1) ou précédent (-1) de `t`, null s'il n'y en a pas. */
export function nextEditPoint(points: number[], t: number, dir: 1 | -1): number | null {
  if (dir > 0) return points.find((p) => p > t + 0.02) ?? null;
  return [...points].reverse().find((p) => p < t - 0.02) ?? null;
}

/** Repère posé à `t` (touche M), ou retiré s'il y en a déjà un à moins de 0,2 s. */
export function toggleMarker(m: Montage, t: number): number[] {
  const ms = m.markers ?? [];
  const near = ms.findIndex((x) => Math.abs(x - t) < 0.2);
  return near >= 0 ? ms.filter((_, i) => i !== near) : [...ms, Math.round(t * 1000) / 1000];
}
