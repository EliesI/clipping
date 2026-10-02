import { describe, expect, it } from "vitest";
import { buildItems, dragResult, viewRange } from "./timeline";
import type { EditorData, Montage } from "./types";

const data = {
  clip: { id: 1, start: 100, end: 110, title: "T", hook_keyword: null, template: "classic", state: "to_review" },
  video: { id: 1, width: 1920, height: 1080, fps: 10, duration: 120, title: null },
  plan: { start: 100, end: 110, fps: 10, fps_str: "10/1", src_w: 1920, src_h: 1080, frames: 100, shots: [
    { a: 0, b: 100, layout: Array(100).fill("S0"), x: Array(100).fill(0.5), zoom: Array(100).fill(1080), sx: null, sy: null, size: null, box: null }] },
  words: [{ w: " a", s: 101, e: 101.3, p: 1 }, { w: " b", s: 102, e: 102.4, p: 1 }], word_offset: 40,
} as unknown as EditorData;
const m = { trim: { start: 100, end: 110 }, framing: [{ start: 103, end: 104, layout: "FIT" }],
  words: { "41": { hidden: true } }, bands: [], broll: [], music: [] } as unknown as Montage;

describe("timeline", () => {
  it("vue limitée à la vidéo, ± 30 s autour du clip", () => {
    expect(viewRange(data, m)).toEqual([70, 120]);
  });
  it("éléments : clip, plan auto, segment retouché, mots avec index absolu", () => {
    const items = buildItems(data, m);
    expect(items.find((i) => i.track === "clip")).toMatchObject({ start: 100, end: 110 });
    expect(items.filter((i) => i.track === "framing").map((i) => i.edited ?? false)).toEqual([false, true]);
    expect(items.filter((i) => i.track === "words").map((i) => [i.id, i.kind ?? null])).toEqual([["40", null], ["41", "hidden"]]);
  });
  it("glisser ne sort pas de la vue et garde une durée minimale", () => {
    const item = { track: "bands", id: "0", start: 105, end: 107, label: "", resizable: true } as const;
    expect(dragResult(item, "move", -100, [70, 120])).toEqual({ start: 70, end: 72 });
    expect(dragResult(item, "end", -5, [70, 120])).toEqual({ start: 105, end: 105.05 });
  });
});
