import type { Action } from "./montage";
import type { EditorData, Montage } from "./types";

export type Track = "clip" | "framing" | "words" | "bands" | "broll" | "music";
export interface TrackItem { track: Track; id: string; start: number; end: number; label: string;
  resizable: boolean; kind?: string; edited?: boolean; }
export const TRACKS: [Track, string][] = [["clip", "Clip"], ["framing", "Cadrage"], ["words", "Sous-titres"],
  ["bands", "Bandes"], ["broll", "B-roll"], ["music", "Musique"]];
const LAYOUT_LABEL: Record<string, string> = { S0: "1 personne", S1: "1 personne", DUO: "2 personnes",
  STACK: "écran partagé", FIT: "image entière" };

export function viewRange(data: EditorData, m: Montage): [number, number] {
  return [Math.max(0, Math.min(data.clip.start, m.trim.start) - 30), Math.min(data.video.duration, Math.max(data.clip.end, m.trim.end) + 30)];
}

export const toPx = (t: number, view: [number, number], pxPerSec: number) => (t - view[0]) * pxPerSec;
export const toTime = (px: number, view: [number, number], pxPerSec: number) => view[0] + px / pxPerSec;

export function buildItems(data: EditorData, m: Montage): TrackItem[] {
  const items: TrackItem[] = [{ track: "clip", id: "clip", start: m.trim.start, end: m.trim.end, label: "Clip", resizable: true }];
  const plan = data.plan;
  if (plan) plan.shots.forEach((sh, i) => {
    const kinds = [...new Set(sh.layout)];
    items.push({ track: "framing", id: `auto-${i}`, start: plan.start + sh.a / plan.fps, end: plan.start + sh.b / plan.fps,
      label: kinds.length === 1 ? LAYOUT_LABEL[kinds[0]] ?? kinds[0] : "mixte", resizable: false, kind: "auto" });
  });
  m.framing.forEach((s, i) => items.push({ track: "framing", id: `seg-${i}`, start: s.start, end: s.end,
    label: `${s.layout ? LAYOUT_LABEL[s.layout] : "automatique"} ✎`, resizable: true, edited: true }));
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
  return items;
}

/** Plage permise et durée [min, max] d'un élément glissé. */
export interface DragLimits { range: [number, number]; len: [number, number] }

const CLIP_PAD = 30, CLIP_LEN: [number, number] = [5, 180], MIN_LEN = 0.05;

/** Bornes d'un glisser, mêmes règles que le serveur : le clip reste à ± 30 s du clip d'origine et dure
 *  de 5 à 180 s ; un segment de cadrage reste entre ses voisins (pas de chevauchement, index stable). */
export function dragLimits(item: TrackItem, data: EditorData, m: Montage): DragLimits {
  const view = viewRange(data, m);
  if (item.track === "clip")
    return { range: [Math.max(0, data.clip.start - CLIP_PAD), Math.min(data.video.duration, data.clip.end + CLIP_PAD)], len: CLIP_LEN };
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
    case "clip": return { type: "setTrim", start, end };
    case "framing": {
      if (!item.id.startsWith("seg-")) return null;
      const index = Number(item.id.slice(4));
      return { type: "upsertSegment", index, seg: { ...m.framing[index], start, end } };
    }
    case "words": return { type: "setWord", index: Number(item.id), edit: { ...(m.words[item.id] ?? {}), start, end } };
    default: return { type: "updateItem", key: item.track, index: Number(item.id), patch: { start, end } };
  }
}
