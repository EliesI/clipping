import { describe, expect, it } from "vitest";
import { hidePhrase, phraseText, rewritePhrase } from "./phrases";
import type { EditorData, Montage, Phrase } from "./types";

const data = { word_offset: 10, words: [
  { w: " salut", s: 0, e: 0.2, p: 1 }, { w: " tout", s: 0.2, e: 0.4, p: 1 }, { w: " le", s: 0.4, e: 0.5, p: 1 },
  { w: " monde", s: 0.5, e: 0.8, p: 1 }] } as unknown as EditorData;
const m = (words: Montage["words"] = {}) => ({ words }) as unknown as Montage;
const p: Phrase = { kind: "subtitle", words: [10, 11, 12], start: 0, end: 0.5 };

describe("phrases", () => {
  it("texte actuel, retouches comprises", () => {
    expect(phraseText(data, m({ 11: { text: "TOUS" } }), p)).toBe("salut TOUS le");
  });
  it("même nombre de mots : un mot par mot, les mots inchangés restent sans retouche", () => {
    expect(rewritePhrase(data, m(), p, "salut tous le")).toEqual({ 11: { text: "tous" } });
  });
  it("moins de mots : les derniers sont masqués et la phrase reste un seul sous-titre", () => {
    expect(rewritePhrase(data, m(), p, "coucou")).toEqual({
      10: { text: "coucou", group: 10 }, 11: { hidden: true, group: 10 }, 12: { hidden: true, group: 10 } });
  });
  it("plus de mots : répartis dans l'ordre sur les mots de la phrase", () => {
    const out = rewritePhrase(data, m(), p, "salut à tous les amis");
    expect([10, 11, 12].map((i) => out[i]?.text ?? data.words[i - 10].w.trim())).toEqual(["salut", "à tous", "les amis"]);
    expect(out[10]).toEqual({ group: 10 });
  });
  it("revenir au texte d'origine efface les retouches de texte, garde le minutage", () => {
    const before = m({ 10: { text: "yo", start: 0.05 }, 11: { hidden: true } });
    expect(rewritePhrase(data, before, p, "salut tout le")).toEqual({ 10: { start: 0.05 } });
  });
  it("masquer une phrase masque tous ses mots", () => {
    expect(hidePhrase(m({ 10: { text: "yo" } }), p)).toEqual({ 10: { text: "yo", hidden: true }, 11: { hidden: true }, 12: { hidden: true } });
  });
});
