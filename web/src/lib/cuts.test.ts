import { describe, expect, it } from "vitest";
import fixture from "./__fixtures__/framing.json";
import { cutEnd, cutFrame, fillerCuts, keptDuration, mergeCuts, outOffset, silenceCuts, wordsCut } from "./cuts";
import type { EditorData, Montage, Plan } from "./types";

describe("coupes : mêmes images et mêmes temps que le moteur", () => {
  it.each(fixture.cuts)("cas %#", ({ args, removed, offsets }) => {
    const [start, fps, frames, trim, cuts, probes] = args as [number, number, number, number[], number[][], number[]];
    const f = cutFrame({ start, fps, frames } as Plan,
      { trim: { start: trim[0], end: trim[1] }, cuts: cuts.map(([a, b]) => ({ start: a, end: b })) });
    expect(f.removed).toEqual(removed);
    probes.forEach((t, i) => expect(outOffset(t, f)).toBeCloseTo(offsets[i], 5));
  });
  it("la lecture saute à la fin du passage coupé", () => {
    const f = cutFrame({ start: 100, fps: 10, frames: 100 } as Plan, { trim: { start: 100, end: 110 }, cuts: [{ start: 102, end: 103 }] });
    expect(cutEnd(102.5, f)).toBeCloseTo(103);
    expect(cutEnd(101.9, f)).toBeNull();
  });
});

const data = { word_offset: 0, words: [
  { w: " salut", s: 100.2, e: 100.6, p: 1 }, { w: " euh", s: 100.7, e: 101.0, p: 1 }, { w: " voilà", s: 102.5, e: 102.9, p: 1 },
  { w: " eu", s: 103.0, e: 103.2, p: 1 }, { w: " Hmm...", s: 103.3, e: 103.6, p: 1 }] } as unknown as EditorData;
const m = (cuts: Montage["cuts"] = []) =>
  ({ trim: { start: 100, end: 110 }, cuts, words: {} }) as unknown as Montage;

describe("coupes proposées", () => {
  it("blancs de plus de 0,6 s, marge gardée autour des mots, fin du clip comprise", () => {
    expect(silenceCuts(data, m())).toEqual([{ start: 101.12, end: 102.38 }, { start: 103.72, end: 110 }]);
  });
  it("hésitations seulement (jamais « eu »), jusqu'aux mots voisins", () => {
    expect(fillerCuts(data, m())).toEqual([{ start: 100.62, end: 101.08 }, { start: 103.22, end: 103.68 }]);
  });
  it("mots sélectionnés : du début du premier à la fin du dernier", () => {
    expect(wordsCut(data, m(), [2, 0])).toEqual({ start: 100.2, end: 102.9 });
  });
  it("fusion, bornage au clip, miettes ignorées ; durée gardée", () => {
    const cuts = mergeCuts(m([{ start: 101, end: 102 }]), [{ start: 101.5, end: 103 }, { start: 109.98, end: 112 }, { start: 99, end: 100.5 }]);
    expect(cuts).toEqual([{ start: 100, end: 100.5 }, { start: 101, end: 103 }]);
    expect(keptDuration({ trim: { start: 100, end: 110 }, cuts })).toBeCloseTo(7.5);
  });
});
