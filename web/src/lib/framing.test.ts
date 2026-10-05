import { describe, expect, it } from "vitest";
import fixture from "./__fixtures__/framing.json";
import { camRect, clipStart, composeRects, frameAt, gameRect, gameRects, panelRects, singleRect, stackRects } from "./framing";
import type { Montage, Plan } from "./types";

describe("formules du moteur", () => {
  it.each(fixture.single)("singleRect %#", ({ args, rect }) => {
    expect(singleRect(...(args as Parameters<typeof singleRect>))).toEqual(rect);
  });
  it.each(fixture.stack)("stackRects %#", ({ args, rects }) => {
    const [w, h, xs, ys, sizes, ff, ow, oh] = args as [number, number, number[], number[], number[], number, number, number];
    expect(stackRects(w, h, xs, ys, sizes, ff, ow, oh)).toEqual(rects);
  });
  it.each(fixture.panels)("panelRects %#", ({ args, rects }) => {
    expect(panelRects(...(args as Parameters<typeof panelRects>))).toEqual(rects);
  });
});

describe("clipStart", () => {
  it("cale le début sur une image comme slice_plan (arrondi au pair de Python)", () => {
    const plan = { start: 0, fps: 25 } as Plan;
    expect(clipStart(plan, 0.5)).toBeCloseTo(0.48);   // 12,5 images → 12 (arrondi au pair)
    expect(clipStart(plan, 0.54)).toBeCloseTo(0.56);  // 13,5 images → 14 (arrondi au pair)
  });
});

describe("frameAt", () => {
  const plan: Plan = { start: 100, end: 102, fps: 10, fps_str: "10/1", src_w: 1920, src_h: 1080, frames: 20, shots: [
    { a: 0, b: 20, layout: Array(20).fill("S0"), x: Array(20).fill(0.3), zoom: Array(20).fill(1080),
      sx: null, sy: null, size: null, box: null }] };
  const montage = { framing: [{ start: 101, end: 101.5, layout: "FIT", x: 0.9 }] } as unknown as Montage;
  it("applique le segment de cadrage", () => {
    expect(frameAt(plan, 100.5, montage).layout).toBe("S0");
    expect(frameAt(plan, 101.2, montage)).toMatchObject({ layout: "FIT", x: 0.9 });
    expect(frameAt(plan, 101.6, montage).x).toBe(0.3);
  });
  it("recadrage manuel : hauteur, centre du jeu et écran partagé sans personnes suivies", () => {
    const m = { framing: [{ start: 101, end: 101.5, layout: "STACK", x: 0.2, y: 0.7,
      panels: [[0.25, 0.5, 0.5], [0.75, 0.5, 0.5]] }] } as unknown as Montage;
    expect(frameAt(plan, 101.2, m)).toMatchObject({ layout: "STACK", x: 0.2, gx: 0.2, y: 0.7,
      panels: [[0.25, 0.5, 0.5], [0.75, 0.5, 0.5]] });
    const noPanels = { framing: [{ start: 101, end: 101.5, layout: "STACK" }] } as unknown as Montage;
    expect(frameAt(plan, 101.2, noPanels).layout).toBe("S0");
    expect(frameAt(plan, 100.5, m)).toMatchObject({ y: null, panels: null, gx: 0.5 });
  });
});

describe("composeRects", () => {
  it("sans bandeau : l'image cadrée occupe toute la sortie", () => {
    expect(composeRects("S0", 0)).toEqual({ band: null, areaH: 1920, panels: [[0, 0, 1080, 1920]] });
    expect(composeRects("STACK", 0).panels).toEqual([[0, 0, 1080, 960], [0, 960, 1080, 960]]);
  });
  it("avec bandeau : bandeau en haut, image cadrée en dessous sur 1920 − bandeau (comme compose)", () => {
    expect(composeRects("FIT", 236)).toEqual({ band: [0, 0, 1080, 236], areaH: 1684, panels: [[0, 236, 1080, 1684]] });
    expect(composeRects("STACK", 236).panels).toEqual([[0, 236, 1080, 842], [0, 1078, 1080, 842]]);
  });
});

describe("jeu sur fond flou et webcam (mêmes formules que le moteur)", () => {
  it.each(fixture.game)("gameRects %#", ({ args, rects }) => {
    expect(gameRects(...(args as [number, number, number, number, number, number, number]))).toEqual(rects);
  });
  it.each(fixture.cam)("camRect %#", ({ args, rect }) => {
    const [box, w, h, ow, ch] = args as [number[], number, number, number, number];
    expect(camRect(box, w, h, ow, ch)).toEqual(rect);
  });
  it.each(fixture.gamecrop)("gameRect %#", ({ args, rect }) => {
    expect(gameRect(...(args as [number, number, number, number, number]))).toEqual(rect);
  });
});
