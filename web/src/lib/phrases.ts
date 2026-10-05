// Sous-titres phrase par phrase : texte d'une phrase du rendu, et retouches de ses mots quand on la réécrit.
import type { EditorData, Montage, Phrase, WordEdit } from "./types";

/** Texte actuel d'un mot de la transcription (retouché ou d'origine). */
export function wordText(data: EditorData, m: Montage, i: number): string {
  return (m.words[String(i)]?.text ?? data.words[i - data.word_offset]?.w ?? "").trim();
}

export function phraseText(data: EditorData, m: Montage, p: Phrase): string {
  return p.words.map((i) => wordText(data, m, i)).filter(Boolean).join(" ");
}

const empty = (e: WordEdit) => !e.text && !e.hidden && e.start == null && e.end == null && e.group == null;

/** Retouches des mots après réécriture de la phrase : les mots tapés sont répartis dans l'ordre sur les mots de la
 * phrase (leur minutage est gardé) ; en trop, ils rejoignent les mots existants ; en moins, les mots restants sont
 * masqués. Si le nombre de mots change, la phrase est gardée en un seul sous-titre. Un mot redevenu identique à
 * l'original perd sa retouche de texte. */
export function rewritePhrase(data: EditorData, m: Montage, p: Phrase, text: string): Montage["words"] {
  const tokens = text.trim().split(/\s+/).filter(Boolean);
  const n = p.words.length, words = { ...m.words };
  const group = tokens.length !== n && tokens.length > 0 ? p.words[0] : undefined;
  p.words.forEach((i, j) => {
    const lo = Math.floor(j * tokens.length / n), hi = Math.floor((j + 1) * tokens.length / n);
    const mine = tokens.length >= n ? tokens.slice(lo, hi).join(" ") : tokens[j] ?? "";
    const original = (data.words[i - data.word_offset]?.w ?? "").trim();
    const prev = words[String(i)] ?? {};
    const e: WordEdit = { ...prev, text: mine && mine !== original ? mine.slice(0, 60) : null, hidden: !mine };
    if (group !== undefined) e.group = group;
    if (!e.text) delete e.text;
    if (!e.hidden) delete e.hidden;
    if (empty(e)) delete words[String(i)]; else words[String(i)] = e;
  });
  return words;
}

/** Phrase masquée : tous ses mots masqués. */
export function hidePhrase(m: Montage, p: Phrase): Montage["words"] {
  const words = { ...m.words };
  for (const i of p.words) words[String(i)] = { ...words[String(i)], hidden: true };
  return words;
}
