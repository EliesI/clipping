// Logique pure des panneaux de l'éditeur : valeurs effectives du style, éléments ajoutés, libellés.
import { ApiError, RenderLimitError, TooBigError, ValidationError } from "./api";
import { msg, type Msg } from "./msg";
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

/** Bande de texte par défaut : 3 s à la tête de lecture, en bas de l'image, sur toute la largeur ; `text` : texte
 * de départ (dans la langue de l'interface). */
export function newBand(t: number, trim: Trim, text = "Texte"): Band {
  return { ...placeAt(t, 3, trim), text, y: 1560, font: "Montserrat ExtraBold", bold: false, size: 64,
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

/** Fichier importé utilisable comme image fixe (logo, incrustation d'image). */
export const isImageAsset = (name: string) => /\.(png|jpe?g|webp)$/i.test(name);

/** Couleur proposée quand on active la mise en valeur du mot prononcé (couleur ASS du rendu, pas de l'interface). */
export const DEFAULT_HIGHLIGHT = "#FFD400";
/** Couleurs par défaut des textes du modèle (celles de clipfactory/config.py), quand le modèle ne les précise pas. */
export const DEFAULT_COLORS = { titleText: "#000000", titleBox: "#FFFFFF", subtitles: "#FFFFFF" };

/** État d'enregistrement à afficher (null : rien) ; `pending` : une retouche n'est pas encore enregistrée.
 * Les messages de validation de l'API (en français) sont repris tels quels : dette assumée (spec §4.5). */
export function saveLabel(state: SaveState, messages: string[], pending: boolean): Msg | null {
  if (state === "saving") return msg("editor.save.saving");
  if (state === "conflict") return msg("editor.save.conflict");
  if (state === "invalid") return msg("editor.save.invalid", { detail: messages.join(" ; ") });
  if (state === "error") return msg("editor.save.error");
  if (pending) return msg("editor.save.pending");
  return state === "saved" ? msg("editor.save.saved") : null;
}

/** Raison pour laquelle le rendu n'est pas possible maintenant (null : il l'est). `untouched` : aucun
 * montage enregistré, ni à l'ouverture ni depuis. */
export function renderBlocked({ readOnly, state, pending, untouched }:
  { readOnly: boolean; state: SaveState; pending: boolean; untouched: boolean }): Msg | null {
  if (readOnly) return msg("editor.render.blocked.readOnly");
  if (state === "conflict") return msg("editor.render.blocked.conflict");
  if (state === "invalid") return msg("editor.render.blocked.invalid");
  // erreur passagère (réseau, serveur) : rien à corriger, l'enregistrement est retenté
  if (state === "error") return msg("editor.render.blocked.error");
  if (state === "saving" || pending) return msg("editor.render.blocked.pending");
  if (untouched) return msg("editor.render.blocked.untouched");
  return null;
}

const STATUS: Record<number, string> = { 403: "forbidden", 404: "notFound", 409: "conflict", 413: "tooLarge",
  415: "unsupported", 429: "tooMany" };

/** Message du site pour une erreur d'appel à l'API (spec §4.5) : selon le statut, le détail de l'API (en
 * français) n'étant repris que pour la validation (422). */
export function apiErrorMsg(e: unknown): Msg {
  if (e instanceof ValidationError) return msg("editor.errors.validation", { detail: e.messages.join(" ; ") });
  if (e instanceof RenderLimitError) return msg("editor.render.limitReached");
  if (e instanceof TooBigError) return msg(e.kind === "audio" ? "editor.errors.fileTooBigAudio" : "editor.errors.fileTooBigVisual");
  if (e instanceof ApiError) {
    if (e.status >= 500) return msg("editor.errors.server");
    return msg(`editor.errors.${STATUS[e.status] ?? "generic"}`);
  }
  // fetch rejeté : réseau coupé ou API injoignable
  if (e instanceof TypeError) return msg("editor.errors.unreachable");
  return msg("editor.errors.generic");
}

/** Temps affiché « 12,34 s » (décimale de la langue). */
export const fmtTime = (s: number, locale = "fr") => `${locale === "fr" ? s.toFixed(2).replace(".", ",") : s.toFixed(2)} s`;
