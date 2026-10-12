import { describe, expect, it } from "vitest";
import { composeAt } from "./compose";
import { reduce } from "./montage";
import { bumpSize, camHeight, centerAction, elementsAt, hit, imageEdit, moveRect, resizeScale, shiftAss, subAt,
  textEdit, type Boxes } from "./stage";
import type { EditorData, Montage, Plan } from "./types";

const plan: Plan = { start: 100, end: 110, fps: 10, fps_str: "10/1", src_w: 1920, src_h: 1080, frames: 100, shots: [
  { a: 0, b: 100, layout: Array(100).fill("S0"), x: Array(100).fill(0.5), zoom: Array(100).fill(1080), sx: null, sy: null,
    size: null, box: null }] };
const data = { plan, stack_spans: [], templates: { classic: { title_bar: { size: 72 } }, gaming: { layout: "camsplit" } },
  video: { id: 1, width: 1920, height: 1080, fps: 10, duration: 600, title: null, cam_box: [0, 0, 400, 300] } } as unknown as EditorData;
const base = (over: Partial<Montage> = {}) => ({ trim: { start: 100, end: 110 }, framing: [], words: {}, title: {},
  style: { template: "classic", overrides: {} }, bands: [], broll: [], music: [], cuts: [], voice_volume: 1,
  hook_keyword: null, ...over }) as Montage;
const band = { start: 100, end: 102, text: "Salut", y: 1500, font: "Montserrat ExtraBold", bold: false, size: 64,
  color: "#FFFFFF", background: "#000000", padding: 18, full_width: false };
const boxes: Boxes = {
  title: { box: [300, 204, 780, 308], band: 0 },
  subs: [{ start: 0, end: 1, w: 400, h: 94, y: 1380, words: [0, 1] }, { start: 3, end: 4, w: 200, h: 94, y: 1380, words: [2] }],
  bands: [{ box: [400, 1482, 680, 1582], start: 0, end: 2 }],
};

describe("éléments sur l'aperçu", () => {
  it("textes au-dessus de l'image ; bandeau seulement pendant son temps ; sous-titres les plus proches", () => {
    const m = base({ bands: [band] });
    const c = composeAt(data, m, 100, 0);
    const els = elementsAt(data, m, boxes, 0.5, c);
    expect(els.map((e) => e.id)).toEqual(["band0", "title", "subs", "zone0"]);
    expect(els[3]).toMatchObject({ kind: "zone", role: "main", rect: [0, 0, 1080, 1920] });
    expect(els.find((e) => e.id === "subs")).toMatchObject({ rect: [340, 1333, 740, 1427], ghost: false });
    expect(elementsAt(data, m, boxes, 2.5, c).find((e) => e.id === "subs")!.ghost).toBe(true);
    expect(elementsAt(data, m, boxes, 5, c).map((e) => e.id)).toEqual(["title", "subs", "zone0"]);
    expect(subAt(boxes, 2.6)!.start).toBe(3);
    expect(hit(els, 540, 250)!.id).toBe("title");
    expect(hit(els, 540, 900)!.id).toBe("zone0");
  });
  it("webcam + jeu : zone webcam puis zone jeu", () => {
    const m = base({ style: { template: "gaming", overrides: {} } });
    const els = elementsAt(data, m, null, 0, composeAt(data, m, 100, 0));
    // la dernière zone (jeu) est devant : elle vient en premier
    expect(els.map((e) => [e.id, e.role, e.rect])).toEqual([["zone1", "game", [0, 608, 1080, 1920]], ["zone0", "cam", [0, 0, 1080, 608]]]);
  });
});

describe("glisser", () => {
  it("aimante au centre, garde l'élément dans l'image, bandeau pleine largeur vertical seulement", () => {
    expect(moveRect([300, 200, 780, 300], 10, 0)).toEqual({ dx: 0, dy: 0, snapped: true });
    expect(moveRect([300, 200, 780, 300], 200, 50)).toEqual({ dx: 200, dy: 50, snapped: false });
    expect(moveRect([300, 200, 780, 300], 900, -500).dx).toBe(300);      // bord droit
    expect(moveRect([300, 200, 780, 300], 0, -500).dy).toBe(-200);       // haut de l'image
    expect(moveRect([0, 1500, 1080, 1600], 300, 20, true)).toEqual({ dx: 0, dy: 20, snapped: true });
    expect(resizeScale([0, 0, 200, 200], [200, 100], [300, 100])).toBeCloseTo(2);
  });
  it("décale seulement les lignes nommées de l'ASS ; le rectangle pleine largeur reste à gauche", () => {
    const ass = ["Dialogue: 1,0:00:00.00,0:00:01.00,Sub,sub,0,0,0,,{\\pos(540,1380)}SALUT",
      "Dialogue: 2,0:00:00.00,0:00:05.00,Title,title,0,0,0,,{\\an8\\pos(540,220)}TITRE",
      "Dialogue: 3,0:00:00.00,0:00:02.00,Band0,band0,0,0,0,,{\\an7\\pos(0,1500)\\p1\\bord0}m 0 0 l 1080 0",
      "Dialogue: 4,0:00:00.00,0:00:02.00,Band0,band0,0,0,0,,{\\an8\\pos(540,1518)}X"].join("\n");
    const out = shiftAss(ass, "band0", 50, -100, 1.5).split("\n");
    expect(out[0]).toBe(ass.split("\n")[0]);
    expect(out[2]).toContain("\\pos(0,1400)\\p1");
    expect(out[3]).toContain("{\\an8\\pos(590,1418)\\fscx150\\fscy150}X");
    expect(shiftAss(ass, "sub", 10, 0).split("\n")[0]).toContain("\\pos(550,1380)");
  });
});

describe("retouches du montage", () => {
  it("titre déplacé : centre x, hauteur, sortie de la bande floue ; recentré : x retiré", () => {
    const m = base();
    const banded = { ...boxes, title: { box: [300, 20, 780, 120], band: 140 } };
    const moved = reduce(m, textEdit(data, m, banded, "title", 100, 300)!);
    expect(moved.style.overrides.title_bar).toEqual({ x: 640, margin_v: 336, avoid_faces: false });
    const back = reduce(moved, centerAction(moved, "title")!);
    expect(back.style.overrides.title_bar).toEqual({ margin_v: 336, avoid_faces: false });
    const bigger = reduce(m, textEdit(data, m, boxes, "title", 0, 0, 1.5)!);
    expect(bigger.style.overrides.title_bar).toEqual({ size: 108 });
  });
  it("sous-titres : x, y et taille ; bandeau : x (pas en pleine largeur), y, taille", () => {
    const m = base({ bands: [band, { ...band, full_width: true }] });
    const subs = reduce(m, textEdit(data, m, boxes, "subs", -200, 100, 0.5)!);
    expect(subs.style.overrides).toEqual({ x: 340, y: 1480, size: 40 });
    const b = reduce(m, textEdit(data, m, boxes, "band0", 100, -100)!);
    expect([b.bands[0].x, b.bands[0].y]).toEqual([640, 1400]);
    const full = reduce(m, textEdit(data, m, { ...boxes, bands: [...boxes.bands!, boxes.bands![0]] }, "band1", 100, 10)!);
    expect([full.bands[1].x, full.bands[1].y]).toEqual([undefined, 1510]);
    expect(reduce(m, bumpSize(data, m, "band0", 1.25)!).bands[0].size).toBe(80);
    expect(reduce(m, bumpSize(data, m, "subs", 10)!).style.overrides.size).toBe(300);   // borné
  });
  it("limite webcam / jeu et image déplacée dans son cadre", () => {
    const m = base();
    expect(reduce(m, camHeight(m, 799)).style.overrides.camsplit).toEqual({ cam_h: 800 });
    expect(reduce(m, camHeight(m, 50)).style.overrides.camsplit).toEqual({ cam_h: 200 });
    const c = composeAt(data, m, 105, 0)!;
    const target = { index: null, seg: { start: 100, end: 110 } };
    const framing = imageEdit(data, m, c, target, 0, -100, 0)!;
    expect(framing).toHaveLength(1);
    expect(framing[0].x!).toBeGreaterThan(0.5);   // image tirée vers la gauche : le cadre va vers la droite
    const zoomed = imageEdit(data, m, c, target, 0, 0, 0, 2)!;
    expect(zoomed[0].zoom).toBe(540);
  });
});

describe("correctifs de la relecture", () => {
  it("webcam + jeu : le titre se règle par l'écart au haut de la zone jeu", () => {
    const m = base({ style: { template: "gaming", overrides: {} } });
    const d = { ...data, templates: { ...data.templates, gaming: { layout: "camsplit", camsplit: { cam_h: 608, title_gap: 52 } } } } as EditorData;
    const box = { ...boxes, title: { box: [300, 644, 780, 748], band: 0 } };
    const moved = reduce(m, textEdit(d, m, box, "title", 0, 200)!);
    expect(moved.style.overrides.camsplit).toEqual({ title_gap: 252 });
    expect(moved.style.overrides.title_bar).toBeUndefined();
  });
  it("déplacements successifs : ils s'additionnent même avec des contours pas encore recalculés", () => {
    let m = base({ bands: [band] });
    for (let i = 0; i < 3; i++) m = reduce(m, textEdit(data, m, boxes, "title", 20, 10)!);
    expect(m.style.overrides.title_bar).toEqual({ x: 600, margin_v: 250 });
    for (let i = 0; i < 2; i++) m = reduce(m, textEdit(data, m, boxes, "band0", -30, 0)!);
    expect(m.bands[0].x).toBe(480);
  });
  it("bandeau écarté d'un autre : le glisser part de la hauteur affichée", () => {
    const m = base({ bands: [band] });
    const pushed = { ...boxes, bands: [{ box: [400, 1582, 680, 1682], start: 0, end: 2, y: 1600, req_y: 1500 }] };
    expect(reduce(m, textEdit(data, m, pushed, "band0", 0, 50)!).bands[0].y).toBe(1650);
    const stale = { ...boxes, bands: [{ box: [400, 1582, 680, 1682], start: 0, end: 2, y: 1600, req_y: 1400 }] };
    expect(reduce(m, textEdit(data, m, stale, "band0", 0, 50)!).bands[0].y).toBe(1550);   // contours périmés : le montage
  });
  it("mise à l'échelle locale : aussi après le mot mis en valeur", () => {
    const line = "Dialogue: 1,0:00:00.00,0:00:01.00,Sub,sub,0,0,0,,{\\pos(540,1380)}{\\c&H0000D4FF&\\fscx108\\fscy108}A{\\r} B";
    expect(shiftAss(line, "sub", 0, 0, 2)).toBe(
      "Dialogue: 1,0:00:00.00,0:00:01.00,Sub,sub,0,0,0,,{\\pos(540,1380)\\fscx200\\fscy200}{\\c&H0000D4FF&\\fscx108\\fscy108}A{\\r\\fscx200\\fscy200} B");
  });
});

it("bandes : l'indice du montage est gardé quand une bande coupée n'a pas de contour", () => {
  const m = base({ bands: [band, { ...band, start: 104, end: 106 }] });
  const only2 = { bands: [{ i: 1, box: [400, 1482, 680, 1582], start: 0, end: 2 }] };
  const els = elementsAt(data, m, only2, 0.5, null);
  expect(els.map((e) => e.id)).toEqual(["band1"]);
  expect(reduce(m, textEdit(data, m, only2, "band1", 0, 10)!).bands[1].y).toBe(1510);
});
