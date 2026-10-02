import { describe, expect, it } from "vitest";
import { drawBroll } from "./draw";

/** Contexte factice : garde l'ordre des opérations de dessin. */
function fakeCtx() {
  const ops: string[] = [];
  const ctx = {
    set fillStyle(v: string) { ops.push(`fillStyle ${v}`); },
    set filter(_v: string) {},
    fillRect: (...a: number[]) => ops.push(`fillRect ${a.join(",")}`),
    drawImage: () => ops.push("drawImage"),
    save: () => {}, restore: () => {}, beginPath: () => {}, rect: () => {}, clip: () => {},
  };
  return { ctx: ctx as unknown as CanvasRenderingContext2D, ops };
}

describe("B-roll de l'aperçu", () => {
  it.each(["cover", "contain"] as const)("fond noir sous le B-roll (%s) : les zones transparentes sont noires comme au rendu", (fit) => {
    const { ctx, ops } = fakeCtx();
    drawBroll(ctx, {} as HTMLImageElement, 400, 300, fit, 1080, 1920);
    expect(ops.slice(0, 2)).toEqual(["fillStyle #000", "fillRect 0,0,1080,1920"]);
    expect(ops).toContain("drawImage");
  });
});
