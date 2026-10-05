// Passages coupés à l'intérieur du clip, avec les règles du moteur (clipfactory/montage/cuts.py) : coupes calées sur
// les images du plan, temps du clip coupé. Plus les coupes proposées : blancs, « euh », mots ou phrase choisis.
import { clipStart } from "./framing";
import type { Cut, EditorData, Montage, Plan } from "./types";

// round() de Python : arrondi au pair (comme framing.ts)
const pyRound = (v: number) => {
  const f = Math.floor(v), d = v - f;
  return d > 0.5 || (d === 0.5 && f % 2 !== 0) ? f + 1 : f;
};
const r3 = (v: number) => Math.round(v * 1000) / 1000;

/** Repère du clip coupé : début (calé sur une image, comme slice_plan), cadence, images [a, b) retirées. */
export interface CutFrame { start: number; fps: number; removed: [number, number][] }

/** Comme removed_frames, sur le plan découpé aux bornes du montage. */
export function cutFrame(plan: Pick<Plan, "start" | "fps" | "frames">, m: Pick<Montage, "trim" | "cuts">): CutFrame {
  const start = clipStart(plan, m.trim.start), fps = plan.fps;
  const a0 = Math.max(0, Math.min(plan.frames, pyRound((m.trim.start - plan.start) * fps)));
  const a1 = Math.max(a0, Math.min(plan.frames, pyRound((m.trim.end - plan.start) * fps)));
  const n = a1 - a0;
  const spans = (m.cuts ?? []).map((c) => [
    Math.max(0, Math.min(n, pyRound((c.start - start) * fps))), Math.max(0, Math.min(n, pyRound((c.end - start) * fps)))])
    .filter(([a, b]) => b > a).sort((x, y) => x[0] - y[0]);
  const removed: [number, number][] = [];
  for (const [a, b] of spans) {
    const last = removed[removed.length - 1];
    if (last && a <= last[1]) last[1] = Math.max(last[1], b); else removed.push([a, b]);
  }
  return { start, fps, removed };
}

/** Comme out_offset : instant source → secondes depuis le début du clip coupé (dans une coupe : la jonction). */
export function outOffset(t: number, f: CutFrame): number {
  const rel = t - f.start;
  let gone = 0;
  for (const [a, b] of f.removed) {
    const lo = a / f.fps, hi = b / f.fps;
    if (rel >= hi) gone += hi - lo;
    else if (rel > lo) return lo - gone;
    else break;
  }
  return rel - gone;
}

/** Fin (temps source) du passage coupé qui contient `t`, null hors coupe : la lecture y saute. */
export function cutEnd(t: number, f: CutFrame): number | null {
  const rel = t - f.start;
  const hit = f.removed.find(([a, b]) => a / f.fps - 1e-6 <= rel && rel < b / f.fps - 1e-6);
  return hit ? f.start + hit[1] / f.fps : null;
}

/** Durée du clip une fois les passages retirés. */
export function keptDuration(m: Pick<Montage, "trim" | "cuts">): number {
  const { start, end } = m.trim;
  return end - start - (m.cuts ?? []).reduce((s, c) => s + Math.max(0, Math.min(c.end, end) - Math.max(c.start, start)), 0);
}

/** Coupes du montage plus `spans` : bornées au clip, fusionnées, triées ; les miettes (< 50 ms) sont ignorées. */
export function mergeCuts(m: Pick<Montage, "trim" | "cuts">, spans: Cut[]): Cut[] {
  const all = [...(m.cuts ?? []), ...spans]
    .map((c) => ({ start: r3(Math.max(c.start, m.trim.start)), end: r3(Math.min(c.end, m.trim.end)) }))
    .filter((c) => c.end - c.start >= 0.05).sort((a, b) => a.start - b.start);
  const out: Cut[] = [];
  for (const c of all) {
    const last = out[out.length - 1];
    if (last && c.start <= last.end + 0.02) last.end = Math.max(last.end, c.end); else out.push({ ...c });
  }
  return out;
}

/** Mots du clip aux instants retouchés (mots masqués compris : ils sont dans le son). */
function spokenWords(data: EditorData, m: Montage) {
  return data.words.map((w, i) => {
    const e = m.words[String(data.word_offset + i)] ?? {};
    return { text: (e.text ?? w.w).trim(), s: e.start ?? w.s, e: e.end ?? w.e };
  }).filter((w) => w.e > m.trim.start && w.s < m.trim.end).sort((a, b) => a.s - b.s);
}

/** Blancs de plus de `minGap` s entre les paroles (et avant la première, après la dernière), en gardant `margin` s
 * de chaque côté pour ne pas couper le souffle d'un mot. */
export function silenceCuts(data: EditorData, m: Montage, minGap = 0.6, margin = 0.12): Cut[] {
  const words = spokenWords(data, m);
  if (!words.length) return [];
  const bounds = [{ e: m.trim.start - margin }, ...words, { s: m.trim.end + margin }] as { s?: number; e?: number }[];
  const out: Cut[] = [];
  for (let i = 0; i + 1 < bounds.length; i++) {
    const from = bounds[i].e!, to = bounds[i + 1].s!;
    if (to - from > minGap) out.push({ start: r3(from + margin), end: r3(to - margin) });
  }
  return out;
}

/** Hésitations (« euh », « heu », « hum », « mmh »…) : le mot et les blancs qui l'entourent, jusqu'aux mots voisins. */
// jamais « eu » (participe d'avoir) ni « bah » (souvent du sens) : seulement des sons sans mot
export const FILLER = /^(e+u+h+|h+e+u+h*|h+u+m+|h*m{2,}h*|m+h+|u+h+m*|u+m+|e+r+m+)$/i;
export function fillerCuts(data: EditorData, m: Montage, pad = 0.08): Cut[] {
  const words = spokenWords(data, m);
  const out: Cut[] = [];
  words.forEach((w, i) => {
    if (!FILLER.test(w.text.replace(/[^\p{L}]/gu, ""))) return;
    const prev = words[i - 1]?.e ?? -Infinity, next = words[i + 1]?.s ?? Infinity;
    out.push({ start: r3(Math.max(prev, w.s - pad)), end: r3(Math.min(next, w.e + pad)) });
  });
  return out;
}

/** Passage couvrant des mots de la transcription (indices) : du début du premier à la fin du dernier. */
export function wordsCut(data: EditorData, m: Montage, indices: number[]): Cut | null {
  const spans = indices.map((i) => {
    const w = data.words[i - data.word_offset], e = m.words[String(i)] ?? {};
    return w ? { s: e.start ?? w.s, e: e.end ?? w.e } : null;
  }).filter((x): x is { s: number; e: number } => !!x);
  if (!spans.length) return null;
  return { start: r3(Math.min(...spans.map((x) => x.s))), end: r3(Math.max(...spans.map((x) => x.e))) };
}
