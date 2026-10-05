import { describe, expect, it } from "vitest";
import { historyReducer, type History, initialMontage, reduce } from "./montage";
import type { EditorData, Plan } from "./types";

const plan: Plan = { start: 100, end: 110, fps: 10, fps_str: "10/1", src_w: 1920, src_h: 1080, frames: 100, shots: [
  { a: 0, b: 40, layout: Array(40).fill("S0"), x: Array(40).fill(0.3), zoom: Array(40).fill(1080), sx: null, sy: null, size: null, box: null },
  { a: 40, b: 100, layout: Array(60).fill("S0"), x: Array(60).fill(0.5), zoom: Array(60).fill(1080), sx: null, sy: null, size: null, box: null }] };
const data = { clip: { id: 1, start: 100, end: 110, title: "T", hook_keyword: null, template: "classic", state: "to_review" },
  montage: null, plan } as unknown as EditorData;

describe("montage", () => {
  it("démarre sur les bornes et le modèle du clip", () => {
    const m = initialMontage(data);
    expect(m.trim).toEqual({ start: 100, end: 110 });
    expect(m.style).toEqual({ template: "classic", overrides: {} });
  });
  it("coupe à la tête de lecture : deux segments couvrant le plan", () => {
    const m = reduce(initialMontage(data), { type: "split", at: 102, plan });
    expect(m.framing).toEqual([{ start: 100, end: 102 }, { start: 102, end: 104 }]);
    const m2 = reduce(m, { type: "upsertSegment", index: 1, seg: { start: 102, end: 104, layout: "FIT" } });
    const m3 = reduce(m2, { type: "split", at: 103, plan });
    expect(m3.framing.map((s) => [s.start, s.end, s.layout ?? null])).toEqual([[100, 102, null], [102, 103, "FIT"], [103, 104, "FIT"]]);
  });
  it("réinitialise un réglage de style", () => {
    let m = reduce(initialMontage(data), { type: "setStyle", field: "size", value: 96 });
    expect(m.style.overrides).toEqual({ size: 96 });
    m = reduce(m, { type: "resetStyle", field: "size" });
    expect(m.style.overrides).toEqual({});
  });
  it("annule et rétablit", () => {
    let h: History = { past: [], present: initialMontage(data), future: [] };
    h = historyReducer(h, { type: "setKeyword", word: "amour" });
    h = historyReducer(h, { type: "undo" });
    expect(h.present.hook_keyword).toBeNull();
    h = historyReducer(h, { type: "redo" });
    expect(h.present.hook_keyword).toBe("amour");
  });
  it("un glisser de plusieurs mouvements = une seule entrée annulable", () => {
    let h: History = { past: [], present: initialMontage(data), future: [] };
    h = historyReducer(h, { type: "setTrim", start: 101, end: 110 });
    h = historyReducer(h, { type: "setTrim", start: 102, end: 110, merge: true });
    h = historyReducer(h, { type: "setTrim", start: 103, end: 110, merge: true });
    expect(h.past).toHaveLength(1);
    expect(h.present.trim).toEqual({ start: 103, end: 110 });
    h = historyReducer(h, { type: "undo" });
    expect(h.present.trim).toEqual({ start: 100, end: 110 });
    expect(h.past).toHaveLength(0);
  });
});

describe("changement de modèle (éditeur v2)", () => {
  const m0 = initialMontage({ clip: { start: 0, end: 10, template: "classic" }, montage: null } as unknown as EditorData);
  it("garde l'interrupteur des sous-titres et la zone webcam, efface les autres réglages", () => {
    let m = reduce(m0, { type: "setStyle", field: "subtitles", value: false });
    m = reduce(m, { type: "setStyle", field: "size", value: 99 });
    m = reduce(m, { type: "setCamBox", box: [10, 10, 300, 170] });
    m = reduce(m, { type: "setTemplate", name: "gaming" });
    expect(m.style).toEqual({ template: "gaming", overrides: { subtitles: false, layout: "camsplit" } });
    expect(m.cam_box).toEqual([10, 10, 300, 170]);
  });
  it("choisir une zone webcam passe en webcam + jeu ; « pas de webcam » retire ce forçage", () => {
    const m = reduce(m0, { type: "setCamBox", box: [10, 10, 300, 170] });
    expect(m.style.overrides.layout).toBe("camsplit");
    const off = reduce(m, { type: "setCamBox", box: [] });
    expect(off.cam_box).toEqual([]);
  });
});

describe("zone webcam : retour au cadrage normal", () => {
  const m0 = initialMontage({ clip: { start: 0, end: 10, template: "classic" }, montage: null } as unknown as EditorData);
  it("« zone de la vidéo » (null) retire le forçage webcam + jeu", () => {
    const m = reduce(reduce(m0, { type: "setCamBox", box: [10, 10, 300, 170] }), { type: "setCamBox", box: null });
    expect(m.cam_box).toBeNull();
    expect(m.style.overrides).toEqual({});
  });
});
