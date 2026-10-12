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

describe("incrustations de l'aperçu : fondu et images", () => {
  it("overlayAlpha : mêmes valeurs que overlay_alpha du moteur", async () => {
    const { overlayAlpha } = await import("./draw");
    const o = { start: 10, end: 14, fade: 1 };
    expect([9.9, 10, 10.5, 12, 13.5, 14].map((t) => overlayAlpha(o, t))).toEqual([0, 0, 0.5, 1, 0.5, 0]);
    // fondu plus long que la moitié de la durée : borné (1 s → fondu de 0,5 s)
    expect(overlayAlpha({ start: 10, end: 11, fade: 3 }, 10.5)).toBe(1);
    expect(overlayAlpha({ start: 10, end: 11, fade: 3 }, 10.25)).toBe(0.5);
    // sans fondu : pleine opacité sur toute sa plage
    expect(overlayAlpha({ start: 10, end: 14 }, 10)).toBe(1);
    expect(overlayAlpha({ start: 10, end: 14, fade: 0 }, 13.99)).toBe(1);
  });

  /** Contexte factice : chaque dessin avec son opacité et ses arguments. */
  function alphaCtx() {
    const draws: { alpha: number; src: unknown; args: number[] }[] = [];
    let alpha = 1, filter = "none";
    const filters: string[] = [];
    const ctx = {
      get globalAlpha() { return alpha; }, set globalAlpha(v: number) { alpha = v; },
      get filter() { return filter; }, set filter(v: string) { filter = v; filters.push(v); },
      drawImage: (src: unknown, ...args: number[]) => draws.push({ alpha, src, args }),
      save: () => {}, restore: () => { filter = "none"; }, beginPath: () => {}, rect: () => {}, clip: () => {},
    };
    return { ctx: ctx as unknown as CanvasRenderingContext2D, draws, filters };
  }

  it("dessin avec l'opacité du fondu, remise à 1 ensuite", async () => {
    const { drawOverlays } = await import("./draw");
    const { ctx, draws } = alphaCtx();
    const video = {} as HTMLVideoElement;
    drawOverlays(ctx, video, 1920, 1080, [{ start: 10, end: 14, fade: 1, src: [0, 0, 0.5, 0.5], dst: [0, 0, 960, 540] }], 10.5);
    expect(draws).toEqual([{ alpha: 0.5, src: video, args: [0, 0, 960, 540, 0, 0, 960, 540] }]);
    expect(ctx.globalAlpha).toBe(1);
  });

  it("incrustation d'image : l'image importée, recadrée au format de la destination ; sautée tant qu'elle n'est pas chargée", async () => {
    const { drawOverlays } = await import("./draw");
    const { ctx, draws } = alphaCtx();
    const logo = { naturalWidth: 400, naturalHeight: 200 } as HTMLImageElement;
    const ov = { start: 0, end: 5, dst: [800, 40, 240, 120], asset: "logo.png" };
    drawOverlays(ctx, {} as HTMLVideoElement, 1920, 1080, [ov], 1, (a) => (a === "logo.png" ? logo : null));
    expect(draws).toEqual([{ alpha: 1, src: logo, args: [0, 0, 400, 200, 800, 40, 240, 120] }]);
    // destination carrée : centre de l'image (cover)
    draws.length = 0;
    drawOverlays(ctx, {} as HTMLVideoElement, 1920, 1080, [{ ...ov, dst: [0, 0, 100, 100] }], 1, () => logo);
    expect(draws[0].args.slice(0, 4)).toEqual([100, 0, 200, 200]);
    draws.length = 0;
    drawOverlays(ctx, {} as HTMLVideoElement, 1920, 1080, [ov], 1, () => ({ naturalWidth: 0 }) as HTMLImageElement);
    drawOverlays(ctx, {} as HTMLVideoElement, 1920, 1080, [ov], 1);
    expect(draws).toEqual([]);
  });

  it("netteté de la webcam : noyau du masque flou 5×5, filtre SVG seulement si le navigateur le permet", async () => {
    const { canvasUrlFilters, drawScene, sharpKernel } = await import("./draw");
    const k = sharpKernel(0.8);
    expect(k).toHaveLength(25);
    expect(k.reduce((a, b) => a + b, 0)).toBeCloseTo(1);   // luminosité gardée
    expect(k[12]).toBeCloseTo(1 + 0.8 - 0.8 * 0.375 * 0.375);
    expect(k[0]).toBeCloseTo(-0.8 / 256);
    const scene = { blur: null, placements: [
      { role: "cam" as const, src: [10, 10, 400, 225], dst: [0, 0, 1080, 608], sharp: 0.8 },
      { role: "game" as const, src: [0, 0, 1000, 1000], dst: [0, 608, 1080, 1312], sharp: 0 }] };
    try {
      canvasUrlFilters(false);   // Safari : dessin normal
      let c = alphaCtx();
      drawScene(c.ctx, {} as HTMLVideoElement, 1920, 1080, scene, null);
      expect(c.filters).toEqual([]);
      expect(c.draws[0].args).toEqual([10, 10, 400, 225, 0, 0, 1080, 608]);
      canvasUrlFilters(true);
      c = alphaCtx();
      drawScene(c.ctx, {} as HTMLVideoElement, 1920, 1080, scene, null);
      expect(c.filters).toEqual(["url(#clipy-sharp-80)"]);
      const f = document.getElementById("clipy-sharp-80");
      expect(f?.firstElementChild?.getAttribute("order")).toBe("5");
      // source prise avec une marge de 3 px de sortie, dessin limité à la zone
      const [sx, sy] = c.draws[0].args;
      expect(sx).toBeLessThan(10); expect(sy).toBeLessThan(10);
      expect(c.draws[1].args).toEqual([0, 0, 1000, 1000, 0, 608, 1080, 1312]);   // le jeu : sans netteté
    } finally { canvasUrlFilters(null); }
  });
});
