import { describe, expect, it } from "vitest";
import { composeAt } from "./compose";
import { DEFAULT_PANELS, clearReframe, fieldsFromRects, freeGaps, segmentAt, targetsFor, updateTargets, withLayout } from "./reframe";
import type { EditorData, Montage, Plan } from "./types";

// deux plans automatiques : 100–104 s (une personne) et 104–110 s (écran partagé possible)
const plan: Plan = { start: 100, end: 110, fps: 10, fps_str: "10/1", src_w: 1920, src_h: 1080, frames: 100, shots: [
  { a: 0, b: 40, layout: Array(40).fill("S0"), x: Array(40).fill(0.3), zoom: Array(40).fill(1080), sx: null, sy: null, size: null, box: null },
  { a: 40, b: 100, layout: Array(60).fill("S0"), x: Array(60).fill(0.5), zoom: Array(60).fill(1080), sx: null, sy: null, size: null, box: null }] };
const data = { plan, stack_spans: [[104, 110]], templates: { classic: {} },
  video: { id: 1, width: 1920, height: 1080, fps: 10, duration: 600, title: null } } as unknown as EditorData;
const m = (framing: Montage["framing"] = []) =>
  ({ trim: { start: 100, end: 110 }, framing, style: { template: "classic", overrides: {} } }) as unknown as Montage;

describe("segment visé", () => {
  it("le segment retouché sous la tête, sinon le morceau libre du plan automatique", () => {
    const mm = m([{ start: 101, end: 102, layout: "FIT" }]);
    expect(segmentAt(data, mm, 101.5)).toEqual({ index: 0, seg: mm.framing[0] });
    expect(segmentAt(data, mm, 103)).toEqual({ index: null, seg: { start: 102, end: 104 } });
    expect(segmentAt(data, mm, 100.5)).toEqual({ index: null, seg: { start: 100, end: 101 } });
    expect(freeGaps(100, 104, mm.framing)).toEqual([{ start: 100, end: 101 }, { start: 102, end: 104 }]);
  });
  it("la sélection de la timeline passe avant la tête de lecture", () => {
    const mm = m([{ start: 101, end: 102 }]);
    const ts = targetsFor(data, mm, { track: "framing", id: "auto-0", ids: ["auto-0", "seg-0"] }, 108);
    expect(ts).toEqual([{ index: null, seg: { start: 100, end: 101 } }, { index: null, seg: { start: 102, end: 104 } },
      { index: 0, seg: mm.framing[0] }]);
    expect(targetsFor(data, mm, null, 108)).toEqual([{ index: null, seg: { start: 104, end: 110 } }]);
  });
});

describe("mise en page de plusieurs segments", () => {
  it("met à jour les existants, crée les autres, garde l'ordre", () => {
    const mm = m([{ start: 101, end: 102, x: 0.2 }]);
    const ts = targetsFor(data, mm, { track: "framing", id: "auto-0", ids: ["auto-0", "seg-0"] }, 100);
    expect(updateTargets(mm, ts, (s) => withLayout(data, s, "FIT"))).toEqual([
      { start: 100, end: 101, layout: "FIT" }, { start: 101, end: 102, x: 0.2, layout: "FIT" }, { start: 102, end: 104, layout: "FIT" }]);
  });
  it("écran partagé sans deux personnes suivies : cadres par défaut ; là où il est possible : automatique", () => {
    expect(withLayout(data, { start: 100, end: 104 }, "STACK").panels).toEqual(DEFAULT_PANELS);
    expect(withLayout(data, { start: 105, end: 108 }, "STACK").panels).toBeUndefined();
  });
});

describe("réglages tirés des cadres", () => {
  it("cadre unique déplacé vers le bas : centre et hauteur, rendus à l'identique par l'aperçu", () => {
    const seg = { start: 100, end: 104, zoom: 540 };
    const c = composeAt(data, m([seg]), 101, 0)!;
    const [x, , cw, ch] = c.src[0];
    const f = fieldsFromRects(c, [[x + 100, 540, cw, ch]], 1920, 1080);
    expect(f).toMatchObject({ y: 0.75, zoom: 540 });
    const again = composeAt(data, m([{ ...seg, ...f }]), 101, 0)!;
    expect(again.src[0]).toEqual([x + 100, 540, cw, ch]);
  });
  it("écran partagé recadré à la main, puis retour à l'automatique", () => {
    const seg = withLayout(data, { start: 100, end: 104 }, "STACK");
    const c = composeAt(data, m([seg]), 101, 0)!;
    expect(c.mode).toBe("stack");
    const f = fieldsFromRects(c, c.src, 1920, 1080);
    f.panels!.flat().forEach((v, i) => expect(v).toBeCloseTo(DEFAULT_PANELS.flat()[i], 2));
    expect(clearReframe({ ...seg, x: 0.1, y: 0.2, zoom: 500 })).toEqual({ start: 100, end: 104, layout: "STACK" });
  });
  it("bornés à [0, 1] même si le cadre sort de l'image", () => {
    const c = composeAt(data, m(), 101, 0)!;
    const [, , cw, ch] = c.src[0];
    expect(fieldsFromRects(c, [[5000, -3000, cw, ch]], 1920, 1080)).toMatchObject({ x: 1, y: 0 });
  });
});

describe("noms des cadrages", () => {
  it("une personne à gauche / à droite et deux personnes ne font qu'un plein cadre", async () => {
    const { sameLayout, commonLayout } = await import("./reframe");
    expect(["S0", "S1", "DUO"].map((l) => sameLayout(l as never))).toEqual(["S0", "S0", "S0"]);
    expect(commonLayout([{ index: 0, seg: { start: 0, end: 1, layout: "S1" } }, { index: 1, seg: { start: 1, end: 2, layout: "DUO" } }])).toBe("S0");
  });
});
