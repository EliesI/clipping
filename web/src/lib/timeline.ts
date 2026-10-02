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
      label: kinds.length === 1 ? LAYOUT_LABEL[kinds[0]] : "mixte", resizable: false, kind: "auto" });
  });
  m.framing.forEach((s, i) => items.push({ track: "framing", id: `seg-${i}`, start: s.start, end: s.end,
    label: `${s.layout ? LAYOUT_LABEL[s.layout] : "automatique"} ✎`, resizable: true, edited: true }));
  data.words.forEach((w, i) => {
    const index = data.word_offset + i, e = m.words[String(index)] ?? {};
    items.push({ track: "words", id: String(index), start: e.start ?? w.s, end: e.end ?? w.e, label: (e.text ?? w.w).trim(),
      resizable: true, kind: e.hidden ? "hidden" : undefined, edited: Object.keys(e).length > 0 || undefined });
  });
  for (const key of ["bands", "broll", "music"] as const)
    m[key].forEach((it, i) => items.push({ track: key, id: String(i), start: it.start, end: it.end,
      label: "text" in it ? it.text : it.asset, resizable: true }));
  return items;
}

export function dragResult(item: Pick<TrackItem, "start" | "end">, mode: "move" | "start" | "end", dt: number,
                           view: [number, number]): { start: number; end: number } {
  const len = item.end - item.start;
  if (mode === "move") {
    const start = Math.min(Math.max(item.start + dt, view[0]), view[1] - len);
    return { start: +start.toFixed(3), end: +(start + len).toFixed(3) };
  }
  if (mode === "start") return { start: +Math.min(Math.max(item.start + dt, view[0]), item.end - 0.05).toFixed(3), end: item.end };
  return { start: item.start, end: +Math.max(Math.min(item.end + dt, view[1]), item.start + 0.05).toFixed(3) };
}
