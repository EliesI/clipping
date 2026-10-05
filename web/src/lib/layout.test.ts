import { describe, expect, it } from "vitest";
import { effectiveLayout } from "./layout";
import type { EditorData, Montage } from "./types";

const data = (cam: number[] | null) => ({
  video: { cam_box: cam },
  templates: { classic: {}, gaming: { layout: "camsplit", camsplit: { cam_h: 608 }, game_band: { frac: 0.8 } } },
}) as unknown as EditorData;
const mt = (template: string, extra: Partial<Montage> = {}) =>
  ({ style: { template, overrides: {} }, ...extra }) as Montage;

describe("effectiveLayout (même règle que prepare_from)", () => {
  it("modèle camsplit avec webcam de la vidéo : camsplit", () => {
    expect(effectiveLayout(data([16, 266, 304, 168]), mt("gaming")))
      .toEqual({ kind: "camsplit", box: [16, 266, 304, 168], camH: 608 });
  });
  it("modèle camsplit sans webcam : jeu sur fond flou", () => {
    expect(effectiveLayout(data(null), mt("gaming"))).toEqual({ kind: "game", frac: 0.8, offsetY: -80 });
    expect(effectiveLayout(data([16, 266, 304, 168]), mt("gaming", { cam_box: [] })).kind).toBe("game");
  });
  it("zone du montage prioritaire", () => {
    expect(effectiveLayout(data(null), mt("gaming", { cam_box: [100, 50, 320, 180] })))
      .toMatchObject({ kind: "camsplit", box: [100, 50, 320, 180] });
  });
  it("modèle auto : cadrage du plan ; override layout camsplit pris en compte", () => {
    expect(effectiveLayout(data([16, 266, 304, 168]), mt("classic")).kind).toBe("plan");
    const forced = { style: { template: "classic", overrides: { layout: "camsplit" } } } as unknown as Montage;
    expect(effectiveLayout(data([16, 266, 304, 168]), forced).kind).toBe("camsplit");
  });
});
