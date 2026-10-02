// Logique pure des panneaux de l'éditeur : valeurs effectives du style, éléments ajoutés, libellés.
import type { SaveState } from "./useAutosave";
import type { Band, Broll, EditorData, FramingSegment, Montage, Music } from "./types";

type Trim = Montage["trim"];

/** Valeur effective d'un réglage de style : celle du montage si elle y est (même nulle), sinon celle du modèle. */
export function styleValue(data: EditorData, m: Montage, field: string): unknown {
  const o = m.style.overrides;
  return Object.prototype.hasOwnProperty.call(o, field) ? o[field] : data.templates[m.style.template]?.[field];
}

/** Barre de titre effective : celle du modèle, complétée par les champs retouchés. */
export function titleBar(data: EditorData, m: Montage): Record<string, unknown> {
  const base = (data.templates[m.style.template]?.title_bar ?? {}) as Record<string, unknown>;
  return { ...base, ...((m.style.overrides.title_bar ?? {}) as Record<string, unknown>) };
}

/** L'écran partagé n'est permis que si [start, end] tient dans un intervalle où deux personnes sont détectées. */
export function canStack(start: number, end: number, spans: [number, number][]): boolean {
  return spans.some(([lo, hi]) => lo - 1e-6 <= start && end <= hi + 1e-6);
}

/** Plus grand intervalle de [lo, hi] que ne couvre aucun segment retouché (null s'il n'en reste pas). */
export function freeSpan(lo: number, hi: number, framing: FramingSegment[]): { start: number; end: number } | null {
  const segs = framing.filter((s) => s.end > lo && s.start < hi).sort((a, b) => a.start - b.start);
  let best: { start: number; end: number } | null = null;
  let cur = lo;
  for (const s of [...segs, { start: hi, end: hi }]) {
    const gap = { start: cur, end: Math.min(s.start, hi) };
    if (gap.end - gap.start > 0.01 && (!best || gap.end - gap.start > best.end - best.start)) best = gap;
    cur = Math.max(cur, s.end);
  }
  return best;
}

/** Index qu'aura `seg` une fois inséré (le réducteur trie les segments par début). */
export function insertedIndex(framing: FramingSegment[], seg: FramingSegment): number {
  return [...framing, seg].sort((a, b) => a.start - b.start).indexOf(seg);
}

const r3 = (v: number) => Math.round(v * 1000) / 1000;

/** Intervalle de durée `len` (au plus la durée du clip) placé à `t`, ramené dans les bornes du clip. */
function placeAt(t: number, len: number, trim: Trim): { start: number; end: number } {
  const size = Math.min(len, trim.end - trim.start);
  const start = Math.min(Math.max(t, trim.start), trim.end - size);
  return { start: r3(start), end: r3(start + size) };
}

/** Bande de texte par défaut : 3 s à la tête de lecture, en bas de l'image, sur toute la largeur. */
export function newBand(t: number, trim: Trim): Band {
  return { ...placeAt(t, 3, trim), text: "Texte", y: 1560, font: "Montserrat ExtraBold", bold: false, size: 64,
    color: "#FFFFFF", background: "#000000", padding: 18, full_width: true };
}

/** B-roll à la tête de lecture : la durée du fichier (vidéo) ou 3 s (image). */
export function newBroll(asset: string, duration: number | null, t: number, trim: Trim): Broll {
  return { ...placeAt(t, duration ?? 3, trim), asset, fit: "cover", sound: false, offset: 0 };
}

/** Musique à la tête de lecture, jusqu'à la fin du fichier ou du clip. */
export function newMusic(asset: string, duration: number | null, t: number, trim: Trim): Music {
  const start = Math.min(Math.max(t, trim.start), trim.end - 1);
  return { ...placeAt(start, duration ?? trim.end - start, trim), asset, offset: 0, volume: 0.25 };
}

const AUDIO = [".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"];
/** Genre d'un fichier importé d'après son extension (mêmes listes que l'API). */
export function assetKind(name: string): "audio" | "visual" {
  const n = name.toLowerCase();
  return AUDIO.some((e) => n.endsWith(e)) ? "audio" : "visual";
}

/** Texte de l'état d'enregistrement ; `pending` : une retouche n'est pas encore enregistrée. */
export function saveLabel(state: SaveState, messages: string[], pending: boolean): string {
  if (state === "saving") return "Enregistrement…";
  if (state === "conflict") return "Conflit de version";
  if (state === "invalid") return `Montage refusé : ${messages.join(" ; ")}`;
  if (state === "error") return `Échec de l'enregistrement : ${messages.join(" ; ")} (nouvelle tentative automatique)`;
  if (pending) return "Modifications non enregistrées";
  return state === "saved" ? "Enregistré" : "";
}

/** Raison pour laquelle le rendu n'est pas possible maintenant (null : il l'est). `untouched` : aucun
 * montage enregistré, ni à l'ouverture ni depuis. */
export function renderBlocked({ readOnly, state, pending, untouched }:
  { readOnly: boolean; state: SaveState; pending: boolean; untouched: boolean }): string | null {
  if (readOnly) return "La vidéo source a été supprimée";
  if (state === "conflict") return "Montage modifié ailleurs : recharge la page";
  if (state === "invalid") return "Corrige d'abord le montage";
  // erreur passagère (réseau, serveur) : rien à corriger, l'enregistrement est retenté
  if (state === "error") return "Enregistrement impossible pour l'instant : nouvelle tentative automatique…";
  if (state === "saving" || pending) return "En attente de l'enregistrement…";
  if (untouched) return "Aucune retouche à rendre pour l'instant";
  return null;
}

/** Temps affiché « 12,34 s » (virgule décimale). */
export const fmtTime = (s: number) => `${s.toFixed(2).replace(".", ",")} s`;
