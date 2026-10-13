import { describe, expect, it } from "vitest";
import fixture from "./__fixtures__/zones.json";
import { composeAt } from "./compose";
import { reduce, type Action } from "./montage";
import { elementsAt, hit } from "./stage";
import type { EditorData, Layout, Montage, Plan, ZoneSlot } from "./types";
import { boundaryAction, currentSlots, moveDst, newOverlay, overlayOrder, overlaySource, resizeDst, stackedPairs,
  zoneBackground, zoneDst, zoneOrder, zonePan, zoneRemove, zoneReset, zoneSource } from "./zones";
import { coverRect, normRect, zoneScene, type ShotFrame } from "./framing";

type Shot = { layout: string[]; x: number[]; zoom: number[]; sx: number[][] | null; sy: number[][] | null;
  size: number[] | null; box: number[] | null; gx: number[] | null; y: (number | null)[] | null;
  panels: (number[][] | null)[] | null; zones: (ZoneSlot[] | null)[] | null; bg: (string | null)[] | null };

/** Image k d'un ShotPlan sérialisé par le moteur. */
function frameOf(sh: Shot, k = 0): ShotFrame {
  return { layout: sh.layout[k] as Layout, x: sh.x[k], zoom: sh.zoom[k], y: sh.y?.[k] ?? null,
    sx: sh.sx ? sh.sx.map((v) => v[k]) : null, sy: sh.sy ? sh.sy.map((v) => v[k]) : null, size: sh.size, box: sh.box,
    panels: sh.panels?.[k] ?? null, gx: sh.gx ? sh.gx[k] : null, zones: sh.zones?.[k] ?? null,
    bg: (sh.bg?.[k] ?? null) as ShotFrame["bg"] };
}

describe("zones : mêmes placements que le moteur (cas partagés)", () => {
  it.each(fixture.cases.map((c, i) => [i, c] as const))("cas %i", (_i, c) => {
    const cam = c.cam ? { box: c.cam.box, camH: c.cam.cam_h, sharpen: c.cam.sharpen } : null;
    const sc = zoneScene(c.w, c.h, frameOf(c.shot as unknown as Shot), fixture.face_frac, 1080, 1920, cam ? 0 : c.band, cam, null);
    expect(sc.blur).toEqual(c.scene.blur);
    expect(sc.placements).toEqual(c.scene.placements);
  });
  it("arrondis de Python (au pair) et bornes", () => {
    expect(coverRect([0, 0, 1000, 1000], 0.5)).toEqual([250, 0, 500, 1000]);
    expect(coverRect([0, 0, 5, 10], 1)).toEqual([0, 2, 5, 5]);
    expect(normRect([0.99, 0.5, 0.5, 0.5], 100, 100)).toEqual([98, 50, 2, 50]);
  });
});

// ---- édition des zones sur l'aperçu ----

const plan: Plan = { start: 100, end: 110, fps: 10, fps_str: "10/1", src_w: 1920, src_h: 1080, frames: 100, shots: [
  { a: 0, b: 100, layout: Array(100).fill("S0"), x: Array(100).fill(0.5), zoom: Array(100).fill(1080), sx: null, sy: null,
    size: null, box: null }] };
const data = { plan, stack_spans: [], templates: { classic: {}, gaming: { layout: "camsplit" } },
  video: { id: 1, width: 1920, height: 1080, fps: 10, duration: 600, title: null, cam_box: [0, 0, 400, 300] } } as unknown as EditorData;
const base = (over: Partial<Montage> = {}) => ({ trim: { start: 100, end: 110 }, framing: [], words: {}, title: {},
  style: { template: "classic", overrides: {} }, bands: [], broll: [], music: [], overlays: [], cuts: [], voice_volume: 1,
  hook_keyword: null, ...over }) as Montage;
const at = (m: Montage) => composeAt(data, m, 105, 0)!;
const apply = (m: Montage, a: Action | null) => { expect(a).not.toBeNull(); return reduce(m, a!); };
const stack = base({ framing: [{ start: 100, end: 110, layout: "STACK", panels: [[0.25, 0.5, 0.5], [0.75, 0.5, 0.5]] }] });

describe("zones de l'aperçu", () => {
  it("sans zones figées : rendu automatique, une zone par placement", () => {
    const c = at(stack);
    expect(c.zoned).toBe(false);
    expect(currentSlots(c)).toEqual([{ role: "p0", dst: [0, 0, 1080, 960], src: null }, { role: "p1", dst: [0, 960, 1080, 960], src: null }]);
  });
  it("première retouche : toute la mise en page est figée dans le segment, puis modifiée", () => {
    const m = apply(base(), zoneDst(data, base(), at(base()), 0, [100, 200, 540, 960]));
    expect(m.framing).toEqual([{ start: 100, end: 110, zones: [{ role: "main", dst: [100, 200, 540, 960], src: null }] }]);
    const c = at(m);
    expect(c.zoned).toBe(true);
    expect(c.scene.blur).toEqual([0, 0, 1080, 1920]);
    expect(c.scene.placements[0]).toMatchObject({ role: "main", dst: [100, 200, 540, 960], src: [656, 0, 608, 1080] });
    // seconde retouche : même segment, les autres zones gardées
    const m2 = apply(m, zoneDst(data, m, c, 0, [0, 0, 540, 960]));
    expect(m2.framing).toHaveLength(1);
    const s = apply(stack, zoneDst(data, stack, at(stack), 1, [540, 960, 540, 960]));
    expect(s.framing[0]).toMatchObject({ layout: "STACK", zones: [{ role: "p0", dst: [0, 0, 1080, 960] }, { role: "p1", dst: [540, 960, 540, 960] }] });
  });
  it("source fixe, puis suivi automatique ; image glissée dans une zone figée", () => {
    const m = apply(base(), zoneSource(data, base(), at(base()), 0, [0.1, 0.2, 0.3, 0.4]));
    expect(m.framing[0].zones![0].src).toEqual([0.1, 0.2, 0.3, 0.4]);
    expect(apply(m, zoneSource(data, m, at(m), 0, null)).framing[0].zones![0].src).toBeNull();
    const panned = apply(m, zonePan(data, m, at(m), 0, -100, 0));
    expect(panned.framing[0].zones![0].src![0]).toBeGreaterThan(0.1);
  });
  it("devant / derrière, suppression, fond noir, mise en page d'origine", () => {
    const c = at(stack);
    const swapped = apply(stack, zoneOrder(data, stack, c, 0, 1));
    expect(swapped.framing[0].zones!.map((z) => z.role)).toEqual(["p1", "p0"]);
    expect(zoneOrder(data, stack, c, 1, 1)).toBeNull();   // déjà devant
    expect(apply(stack, zoneRemove(data, stack, c, 0)).framing[0].zones!.map((z) => z.role)).toEqual(["p1"]);
    const black = apply(stack, zoneBackground(data, stack, c, "black"));
    expect(black.framing[0]).toMatchObject({ background: "black", zones: [{ role: "p0" }, { role: "p1" }] });
    expect(at(black).scene.blur).toBeNull();
    expect(zoneReset(data, stack, c)).toBeNull();   // rien de figé
    const back = apply(black, zoneReset(data, black, at(black)));
    expect(back.framing).toEqual(stack.framing);     // le segment garde son écran partagé
    const only = apply(base(), zoneDst(data, base(), at(base()), 0, [0, 0, 540, 960]));
    expect(apply(only, zoneReset(data, only, at(only))).framing).toEqual([]);   // segment créé pour les zones : retiré
  });
  it("limite entre deux zones empilées : les deux changent (aimantée au milieu)", () => {
    const c = at(stack);
    expect(stackedPairs(c.scene.placements.map((p) => p.dst))).toEqual([[0, 1, 960]]);
    const m = apply(stack, boundaryAction(data, stack, c, 0, 1, 1152));
    expect(m.framing[0].zones!.map((z) => z.dst)).toEqual([[0, 0, 1080, 1152], [0, 1152, 1080, 768]]);
    expect(apply(stack, boundaryAction(data, stack, c, 0, 1, 970)).framing[0].zones![0].dst).toEqual([0, 0, 1080, 960]);
    expect(apply(stack, boundaryAction(data, stack, c, 0, 1, 5000)).framing[0].zones![1].dst).toEqual([0, 1904, 1080, 16]);
  });
  it("webcam + jeu figés : la limite est celle des zones", () => {
    const g = base({ style: { template: "gaming", overrides: {} } });
    const c = at(g);
    expect(c.scene.placements.map((p) => p.role)).toEqual(["cam", "game"]);
    const m = apply(g, boundaryAction(data, g, c, 0, 1, 800));
    expect(at(m).scene.placements.map((p) => p.dst)).toEqual([[0, 0, 1080, 800], [0, 800, 1080, 1120]]);
  });
});

describe("gestes : destination", () => {
  it("déplacer : aimanté au centre, aux bords des autres zones, gardé dans la sortie", () => {
    expect(moveDst([300, 100, 400, 300], 35, 0, [])).toEqual({ dst: [340, 100, 400, 300], guides: { x: 540, y: null } });
    expect(moveDst([100, 500, 490, 300], 5, 0, [[600, 0, 200, 200]]).dst).toEqual([110, 500, 490, 300]);
    expect(moveDst([0, 0, 400, 300], -50, 2000, null).dst).toEqual([0, 1620, 400, 300]);
  });
  it("redimensionner : format gardé, Maj libre, au moins 16 px, coin opposé fixe", () => {
    expect(resizeDst([0, 0, 540, 960], [1, 1], [300, 900], false, null).dst).toEqual([0, 0, 506, 900]);
    expect(resizeDst([0, 0, 540, 960], [1, 1], [300, 900], true, null).dst).toEqual([0, 0, 300, 900]);
    expect(resizeDst([0, 0, 540, 960], [1, 1], [5, 5], true, null).dst).toEqual([0, 0, 16, 16]);
    expect(resizeDst([500, 500, 200, 200], [0, 0], [450, 300], true, null).dst).toEqual([450, 300, 250, 400]);
    expect(resizeDst([0, 0, 540, 960], [1, 1], [5000, 5000], false, null).dst).toEqual([0, 0, 1080, 1920]);   // bornée
  });
});

describe("incrustations", () => {
  const ov = { start: 101, end: 104, src: [0.1, 0.1, 0.2, 0.2], dst: [100, 100, 400, 300] };
  it("« + Zone » : 540 px au centre, au format de la source, de la tête de lecture à +10 s dans le clip", () => {
    expect(newOverlay([0.1, 0.1, 0.2, 0.2], 1920, 1080, 105, { start: 100, end: 120 }))
      .toEqual({ start: 105, end: 115, src: [0.1, 0.1, 0.2, 0.2], dst: [270, 808, 540, 304] });
    expect(newOverlay([0, 0, 0.5, 1], 1920, 1080, 108, { start: 100, end: 110 })).toMatchObject({ start: 108, end: 110 });
    expect(newOverlay([0, 0, 0.5, 1], 1920, 1080, 50, { start: 100, end: 110 })).toMatchObject({ start: 100, end: 110 });
  });
  it("bornes non arrondies (clip à 30 i/s) : l'incrustation n'en sort pas", () => {
    const trim = { start: 44.03333333333333, end: 50.46666666666667 };
    const o = newOverlay([0, 0, 0.5, 1], 1920, 1080, 0, trim);
    expect(o.start).toBeGreaterThanOrEqual(trim.start);
    expect(o.end).toBeLessThanOrEqual(trim.end);
  });
  it("sélectionnables pendant leur temps, devant les zones, la dernière d'abord", () => {
    const m = base({ overlays: [ov, { ...ov, dst: [200, 200, 400, 300] }, { ...ov, start: 106, end: 108 }] });
    const c = composeAt(data, m, 102, 0)!;
    const els = elementsAt(data, m, null, 2, c);
    expect(els.map((e) => e.id)).toEqual(["overlay1", "overlay0", "zone0"]);
    expect(hit(els, 250, 250)!.id).toBe("overlay1");
    expect(elementsAt(data, m, null, 5, composeAt(data, m, 105, 0)).map((e) => e.id)).toEqual(["zone0"]);
  });
  it("redécoupée : la largeur est gardée, la hauteur suit le format ; ordre", () => {
    const m = base({ overlays: [ov, ov] });
    expect(overlaySource(m, 0, [0, 0, 0.25, 1], 1920, 1080)).toEqual({ type: "updateItem", key: "overlays", index: 0,
      patch: { src: [0, 0, 0.25, 1], dst: [100, 100, 400, 900] } });
    expect(overlayOrder(m, 0, 1)).toEqual({ type: "setList", key: "overlays", items: [ov, ov] });
    expect(overlayOrder(m, 1, 1)).toBeNull();
  });
});

describe("logo et fondu des incrustations", () => {
  it("+ Logo : en haut à droite, 240 px de large au format de l'image, marge de 40 px, tout le clip", async () => {
    const { newLogo } = await import("./zones");
    expect(newLogo("logo.png", 400, 200, { start: 100, end: 110 })).toEqual({ start: 100, end: 110, src: [0, 0, 1, 1],
      dst: [800, 40, 240, 120], asset: "logo.png", fade: 0 });
    expect(newLogo("haut.png", 100, 300, { start: 100, end: 110 }).dst).toEqual([800, 40, 240, 720]);
  });
  it("changer l'image : image entière, même largeur et même coin, au format de la nouvelle image", async () => {
    const { overlayImage } = await import("./zones");
    const m = base({ overlays: [{ start: 100, end: 110, src: [0.1, 0.1, 0.5, 0.5], dst: [800, 40, 240, 120], asset: "a.png" }] });
    expect(overlayImage(m, 0, "b.png", 300, 300)).toEqual({ type: "updateItem", key: "overlays", index: 0,
      patch: { src: [0, 0, 1, 1], dst: [800, 40, 240, 240], asset: "b.png" } });
    expect(overlayImage(m, 3, "b.png", 300, 300)).toBeNull();
  });
  it("fondu : borné à 0–3 s, au dixième", async () => {
    const { overlayFade } = await import("./zones");
    expect(overlayFade(2, 0.5)).toEqual({ type: "updateItem", key: "overlays", index: 2, patch: { fade: 0.5 } });
    expect(overlayFade(0, 7)).toEqual({ type: "updateItem", key: "overlays", index: 0, patch: { fade: 3 } });
    expect(overlayFade(0, -1)).toEqual({ type: "updateItem", key: "overlays", index: 0, patch: { fade: 0 } });
    expect(overlayFade(0, 0.26)).toEqual({ type: "updateItem", key: "overlays", index: 0, patch: { fade: 0.3 } });
  });
  it("zoom d'une image : dans l'image (taille connue), rien sinon", async () => {
    const { overlayZoom } = await import("./zones");
    const m = base({ overlays: [{ start: 100, end: 110, dst: [800, 40, 240, 120], asset: "a.png" }] });
    expect(overlayZoom(data, m, 0, 2)).toBeNull();
    expect(overlayZoom(data, m, 0, 2, [400, 200])).toEqual({ type: "updateItem", key: "overlays", index: 0,
      patch: { src: [0.25, 0.25, 0.5, 0.5] } });
  });
});
