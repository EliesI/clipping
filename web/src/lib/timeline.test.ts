import { describe, expect, it } from "vitest";
import { LONG_PRESS_MS, TOUCH_SLOP, buildItems, deleteSelection, mergeSelection, selectItem, selectTrack, touchStep, dragAction, dragLimits, dragResult, viewRange } from "./timeline";
import type { TrackItem } from "./timeline";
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
    // libellés de l'interface en clés de traduction ; les textes du montage (mots, bandes, fichiers) tels quels
    expect(items.find((i) => i.track === "clip")).toMatchObject({ labelKey: "editor.tracks.clip" });
    expect(items.filter((i) => i.track === "framing").map((i) => i.labelKey)).toEqual(["editor.layouts.S0", "editor.layouts.FIT"]);
    expect(items.find((i) => i.track === "words")).toMatchObject({ label: "a" });
    expect(items.filter((i) => i.track === "words").map((i) => [i.id, i.kind ?? null])).toEqual([["40", null], ["41", "hidden"]]);
  });
  it("mots hors de la vue (marge du chargement) : absents de la piste, donc jamais inaccessibles", () => {
    const d = { ...data, words: [{ w: " x", s: 69, e: 69.6, p: 1 }, ...data.words, { w: " y", s: 120.2, e: 120.5, p: 1 }],
      word_offset: 39 } as EditorData;
    expect(buildItems(d, m).filter((i) => i.track === "words").map((i) => i.id)).toEqual(["40", "41"]);
  });
  it("glisser ne sort pas de la vue et garde une durée minimale", () => {
    const item = { track: "bands", id: "0", start: 105, end: 107, label: "", resizable: true } as const;
    expect(dragResult(item, "move", -100, [70, 120])).toEqual({ start: 70, end: 72 });
    expect(dragResult(item, "end", -5, [70, 120])).toEqual({ start: 105, end: 105.05 });
  });
  it("bornes du clip : ± 30 s autour du clip d'origine, quel que soit le découpage courant", () => {
    const moved = { ...m, trim: { start: 70, end: 110 } } as Montage;
    const clip = buildItems(data, moved).find((i) => i.track === "clip")!;
    const lim = dragLimits(clip, data, moved);
    expect(lim).toEqual({ range: [70, 120], len: [5, 180] });
    expect(dragResult(clip, "start", -30, lim.range, lim.len)).toEqual({ start: 70, end: 110 });
  });
  it("durée du clip limitée à [5 s, 180 s]", () => {
    const clip = { track: "clip", id: "clip", start: 100, end: 110, label: "", resizable: true } as const;
    expect(dragResult(clip, "end", -8, [70, 120], [5, 180])).toEqual({ start: 100, end: 105 });
    expect(dragResult(clip, "start", 8, [70, 120], [5, 180])).toEqual({ start: 105, end: 110 });
    const long = { ...clip, start: 0, end: 170 };
    expect(dragResult(long, "end", 50, [0, 300], [5, 180])).toEqual({ start: 0, end: 180 });
    expect(dragResult({ ...long, start: 30, end: 200 }, "start", -50, [0, 300], [5, 180])).toEqual({ start: 20, end: 200 });
  });
  it("un segment de cadrage reste entre ses voisins (son index ne change pas)", () => {
    const m2 = { ...m, framing: [{ start: 101, end: 102 }, { start: 103, end: 104 }, { start: 106, end: 107 }] } as Montage;
    const seg: TrackItem = buildItems(data, m2).find((i) => i.id === "seg-1")!;
    const lim = dragLimits(seg, data, m2);
    expect(lim.range).toEqual([102, 106]);
    expect(dragResult(seg, "move", 5, lim.range, lim.len)).toEqual({ start: 105, end: 106 });
    expect(dragResult(seg, "start", -5, lim.range, lim.len)).toEqual({ start: 102, end: 104 });
    const word = buildItems(data, m2).find((i) => i.track === "words")!;
    expect(dragLimits(word, data, m2).range).toEqual([70, 120]);
  });
  it("action du glisser : aucune si les bornes n'ont pas bougé, sinon celle de la piste", () => {
    const items = buildItems(data, m);
    const clip = items.find((i) => i.track === "clip")!, word = items.find((i) => i.id === "41")!;
    expect(dragAction(clip, m, 100, 110)).toBeNull();
    expect(dragAction(clip, m, 99, 110)).toEqual({ type: "setTrim", start: 99, end: 110 });
    expect(dragAction(word, m, 102.5, 102.9)).toEqual({ type: "setWord", index: 41, edit: { hidden: true, start: 102.5, end: 102.9 } });
    expect(dragAction(items.find((i) => i.id === "auto-0")!, m, 101, 102)).toBeNull();
  });
});


describe("appui tactile sur la timeline", () => {
  it("attend tant que le doigt est immobile et l'appui court", () => {
    expect(touchStep(0, 0, 0)).toBe("wait");
    expect(touchStep(LONG_PRESS_MS - 1, 3, 4)).toBe("wait");
  });
  it("un déplacement avant l'appui long : défilement natif, pas de glisser", () => {
    expect(touchStep(50, TOUCH_SLOP + 1, 0)).toBe("scroll");
    expect(touchStep(50, 0, -(TOUCH_SLOP + 1))).toBe("scroll");
    expect(touchStep(LONG_PRESS_MS + 100, 8, 8)).toBe("scroll");
  });
  it("appui long immobile : le glisser démarre", () => {
    expect(touchStep(LONG_PRESS_MS, 0, 0)).toBe("drag");
    expect(touchStep(LONG_PRESS_MS + 50, 5, 5)).toBe("drag");
  });
});

describe("sélection multiple, fusion et suppression", () => {
  const d2 = { ...data, plan: { ...data.plan!, shots: [
    { a: 0, b: 30, layout: Array(30).fill("S0"), x: Array(30).fill(0.5), zoom: Array(30).fill(1080), sx: null, sy: null, size: null, box: null },
    { a: 30, b: 100, layout: Array(70).fill("S1"), x: Array(70).fill(0.5), zoom: Array(70).fill(1080), sx: null, sy: null, size: null, box: null }] },
    words: [{ w: " a", s: 101, e: 101.3, p: 1 }, { w: " b", s: 101.4, e: 101.6, p: 1 }, { w: " c", s: 101.7, e: 102, p: 1 }] } as unknown as EditorData;
  const m2 = { trim: { start: 100, end: 110 }, words: {}, bands: [], broll: [], music: [],
    framing: [{ start: 105, end: 106, layout: "FIT" }, { start: 106, end: 107, layout: "GAME", x: 0.4 }, { start: 108, end: 109, layout: "S0" }] } as unknown as Montage;
  const items = buildItems(d2, m2);

  it("Maj+clic : plage sur la piste ; Ctrl+clic : ajout ; nom de piste : toute la piste", () => {
    const one = selectItem(null, items.find((i) => i.id === "seg-0")!, "single", items);
    expect(one).toEqual({ track: "framing", id: "seg-0", ids: ["seg-0"] });
    const range = selectItem(one, items.find((i) => i.id === "seg-2")!, "range", items);
    expect(range?.ids).toEqual(["seg-0", "seg-1", "auto-1", "seg-2"].filter((id) => range!.ids.includes(id)));
    expect(range?.ids).toContain("seg-1");
    const toggled = selectItem(one, items.find((i) => i.id === "seg-2")!, "toggle", items);
    expect(toggled?.ids).toEqual(["seg-0", "seg-2"]);
    expect(selectTrack("words", items)?.ids).toEqual(["40", "41", "42"]);
  });

  it("fusionner deux segments contigus : un seul, réglages du premier", () => {
    const a = mergeSelection({ track: "framing", id: "seg-0", ids: ["seg-0", "seg-1"] }, items, m2);
    expect(a).toMatchObject({ type: "setFraming" });
    const framing = (a as { framing: Montage["framing"] }).framing;
    expect(framing).toEqual([{ start: 105, end: 107, layout: "FIT" }, { start: 108, end: 109, layout: "S0" }]);
  });

  it("fusionner avec un trou : refusé", () => {
    expect(mergeSelection({ track: "framing", id: "seg-1", ids: ["seg-1", "seg-2"] }, items, m2)).toBeNull();
  });

  it("fusionner des mots : un seul groupe ; supprimer des mots : masqués", () => {
    const sel = { track: "words" as const, id: "40", ids: ["40", "41", "42"] };
    const merged = mergeSelection(sel, items, m2) as { type: string; words: Montage["words"] };
    expect(merged.type).toBe("setWords");
    const groups = new Set(["40", "41", "42"].map((k) => merged.words[k].group));
    expect(groups.size).toBe(1);
    const del = deleteSelection({ track: "words", id: "40", ids: ["40", "41"] }, items, m2) as { words: Montage["words"] };
    expect(del.words["40"].hidden && del.words["41"].hidden).toBe(true);
  });

  it("supprimer un plan automatique : sans effet ; des segments : retirés", () => {
    expect(deleteSelection({ track: "framing", id: "auto-0", ids: ["auto-0"] }, items, m2)).toBeNull();
    const del = deleteSelection({ track: "framing", id: "seg-0", ids: ["seg-0", "seg-2", "auto-1"] }, items, m2) as { framing: Montage["framing"] };
    expect(del.framing).toEqual([{ start: 106, end: 107, layout: "GAME", x: 0.4 }]);
  });
});

describe("fusion du cadrage : montage toujours valide", () => {
  const d3 = { ...data, stack_spans: [[100, 103]], plan: { ...data.plan!, shots: [
    { a: 0, b: 30, layout: Array(30).fill("STACK"), x: Array(30).fill(0.5), zoom: Array(30).fill(1080), sx: [[0.2], [0.8]], sy: [[0.3], [0.3]], size: [0.1, 0.1], box: null },
    { a: 30, b: 100, layout: Array(70).fill("S0"), x: Array(70).fill(0.5), zoom: Array(70).fill(1080), sx: null, sy: null, size: null, box: null }] } } as unknown as EditorData;
  const m3 = { trim: { start: 100, end: 110 }, words: {}, bands: [], broll: [], music: [], framing: [] } as unknown as Montage;
  const items3 = buildItems(d3, m3);
  it("écran partagé étendu hors de sa plage : refusé", () => {
    expect(mergeSelection({ track: "framing", id: "auto-0", ids: ["auto-0", "auto-1"] }, items3, m3,
                          { stackSpans: d3.stack_spans, autoGame: false })).toBeNull();
  });
  it("jeu sur fond flou automatique : la fusion de plans auto ne recopie pas leur cadrage", () => {
    const a = mergeSelection({ track: "framing", id: "auto-1", ids: ["auto-1"].concat("auto-0") }, items3, m3,
                             { stackSpans: d3.stack_spans, autoGame: true }) as { framing: Montage["framing"] };
    expect(a.framing).toEqual([{ start: 100, end: 110 }]);
  });
  it("plage : contiguïté mesurée sur la fin la plus lointaine", () => {
    const m4 = { ...m3, framing: [{ start: 100, end: 101, layout: "FIT" }, { start: 104, end: 105, layout: "FIT" }] } as unknown as Montage;
    const it4 = buildItems(d3, m4);
    const a = mergeSelection({ track: "framing", id: "seg-0", ids: ["seg-0", "auto-0", "auto-1", "seg-1"] }, it4, m4,
                             { stackSpans: [], autoGame: false }) as { framing: Montage["framing"] } | null;
    expect(a?.framing).toEqual([{ start: 100, end: 110, layout: "FIT" }]);
  });
});

describe("sélection au lasso", () => {
  it("blocs de plusieurs pistes ; la piste principale est la première ; le clip n'est jamais pris", async () => {
    const { boxSelect, idsOf, selCount } = await import("./timeline");
    const sel = boxSelect([{ track: "words", id: "2" }, { track: "clip", id: "clip" }, { track: "framing", id: "seg-0" },
      { track: "words", id: "3" }], null, false);
    expect(sel).toMatchObject({ track: "framing", id: "seg-0", ids: ["seg-0"] });
    expect(idsOf(sel, "words")).toEqual(["2", "3"]);
    expect(selCount(sel)).toBe(3);
    expect(boxSelect([], null, false)).toBeNull();
  });
  it("une seule piste : sélection simple ; Maj/Ctrl ajoute à la sélection existante", async () => {
    const { boxSelect, idsOf } = await import("./timeline");
    const one = boxSelect([{ track: "words", id: "1" }], null, false);
    expect(one).toEqual({ track: "words", id: "1", ids: ["1"] });
    const more = boxSelect([{ track: "bands", id: "0" }], one, true);
    expect(idsOf(more, "words")).toEqual(["1"]);
    expect(idsOf(more, "bands")).toEqual(["0"]);
  });
  it("suppression sur plusieurs pistes : une seule annulation", async () => {
    const { deleteSelection } = await import("./timeline");
    const m = { framing: [], words: {}, bands: [{ start: 1, end: 2 }], broll: [], music: [], cuts: [] } as unknown as Montage;
    const a = deleteSelection({ track: "words", id: "1", ids: ["1"], groups: { words: ["1"], bands: ["0"] } }, [], m);
    expect(a?.type).toBe("batch");
  });
});

describe("couper (C)", () => {
  const plan = { start: 0, end: 10, fps: 10, fps_str: "10/1", src_w: 1920, src_h: 1080, frames: 100,
    shots: [{ a: 0, b: 100, layout: [], x: [], zoom: [], sx: null, sy: null, size: null, box: null }] } as unknown as import("./types").Plan;
  const m = { trim: { start: 0, end: 10 }, framing: [], words: {}, cuts: [],
    bands: [{ start: 1, end: 5, text: "a" }, { start: 6, end: 9, text: "b" }],
    broll: [{ start: 2, end: 8, asset: "x.mp4", offset: 1 }], music: [] } as unknown as Montage;
  it("sans sélection : toutes les pistes qui passent sous la tête de lecture", async () => {
    const { splitAt } = await import("./timeline");
    const a = splitAt(plan, m, null, 3);
    expect(a?.type).toBe("batch");
    const acts = (a as { actions: { type: string; key?: string; items?: { start: number; end: number; offset?: number }[] }[] }).actions;
    expect(acts.map((x) => x.key ?? x.type)).toEqual(["setSplits", "split", "bands", "broll"]);
    expect(acts[2].items!.map((b) => [b.start, b.end])).toEqual([[1, 3], [3, 5], [6, 9]]);
    expect(acts[3].items!.map((b) => [b.start, b.end, b.offset])).toEqual([[2, 3, 1], [3, 8, 2]]);
  });
  it("avec sélection : seulement les éléments choisis, s'ils contiennent l'instant", async () => {
    const { splitAt } = await import("./timeline");
    const a = splitAt(plan, m, { track: "bands", id: "1", ids: ["1"] }, 7);
    expect(a).toMatchObject({ type: "setList", key: "bands" });
    expect(splitAt(plan, m, { track: "bands", id: "1", ids: ["1"] }, 3)).toBeNull();
    expect(splitAt(plan, m, { track: "words", id: "4", ids: ["4"] }, 3)).toBeNull();
  });
});

describe("clip coupé en morceaux (C)", () => {
  const m = { trim: { start: 0, end: 20 }, framing: [], words: {}, cuts: [], bands: [], broll: [], music: [] } as unknown as Montage;
  it("C sur le clip pose un point de coupe ; le clip devient deux morceaux, bords intérieurs fixes", async () => {
    const { splitAt, clipPieces, buildItems } = await import("./timeline");
    const a = splitAt(null, m, { track: "clip", id: "clip", ids: ["clip"] }, 8);
    expect(a).toEqual({ type: "setSplits", splits: [8] });
    const cut = { ...m, splits: [8] };
    expect(clipPieces(cut)).toEqual([[0, 8], [8, 20]]);
    const items = buildItems({ plan: null, words: [], word_offset: 0, clip: { start: 0, end: 20 },
      video: { duration: 600 } } as unknown as EditorData, cut).filter((i) => i.track === "clip");
    expect(items.map((i) => [i.id, i.noStart, i.noEnd])).toEqual([["clip-0", false, true], ["clip-1", true, false]]);
  });
  it("supprimer un morceau le retire de la vidéo (cut), jamais sous 5 s", async () => {
    const { deleteSelection } = await import("./timeline");
    const cut = { ...m, splits: [8, 17] };
    expect(deleteSelection({ track: "clip", id: "clip-0", ids: ["clip-0"] }, [], cut))
      .toEqual({ type: "setList", key: "cuts", items: [{ start: 0, end: 8 }] });
    expect(deleteSelection({ track: "clip", id: "clip-0", ids: ["clip-0", "clip-1"] }, [], cut)).toBeNull();
  });
});

describe("magnétisme, points de montage, repères", () => {
  it("le bord le plus proche s'aimante à moins de la tolérance", async () => {
    const { snapShift, snapTo } = await import("./timeline");
    expect(snapTo(4.93, [1, 5, 9], 0.1)).toBe(5);
    expect(snapTo(4.5, [1, 5, 9], 0.1)).toBeNull();
    expect(snapShift({ start: 2.05, end: 4.95 }, "move", [5], 0.1)).toBeCloseTo(0.05);
    expect(snapShift({ start: 2.05, end: 4.95 }, "start", [5], 0.1)).toBe(0);
  });
  it("points de montage suivant / précédent ; M pose puis retire un repère", async () => {
    const { nextEditPoint, toggleMarker } = await import("./timeline");
    expect(nextEditPoint([0, 3, 7, 10], 3, 1)).toBe(7);
    expect(nextEditPoint([0, 3, 7, 10], 3, -1)).toBe(0);
    expect(nextEditPoint([0, 3], 3, 1)).toBeNull();
    const m = { markers: [4] } as unknown as Montage;
    expect(toggleMarker(m, 6)).toEqual([4, 6]);
    expect(toggleMarker(m, 4.1)).toEqual([]);
  });
});

describe("piste des incrustations", () => {
  const ov = { start: 101, end: 105, src: [0.1, 0.1, 0.2, 0.2], dst: [100, 100, 540, 304] };
  const mo = { ...m, framing: [], overlays: [ov, { ...ov, start: 106, end: 108 }] } as unknown as Montage;
  const items = buildItems(data, mo).filter((i) => i.track === "overlays");
  it("un bloc par incrustation, libellé traduit", () => {
    expect(items.map((i) => [i.id, i.start, i.end, i.labelKey, i.resizable]))
      .toEqual([["0", 101, 105, "editor.timeline.overlayItem", true], ["1", 106, 108, "editor.timeline.overlayItem", true]]);
    expect(buildItems(data, m).some((i) => i.track === "overlays")).toBe(false);   // montage d'avant les incrustations
  });
  it("déplacer et étirer : bornes de l'incrustation", () => {
    const moved = dragResult(items[0], "move", 2, viewRange(data, mo));
    expect(dragAction(items[0], mo, moved.start, moved.end)).toEqual({ type: "updateItem", key: "overlays", index: 0, patch: { start: 103, end: 107 } });
    const end = dragResult(items[1], "end", 1, viewRange(data, mo));
    expect(dragAction(items[1], mo, end.start, end.end)).toEqual({ type: "updateItem", key: "overlays", index: 1, patch: { start: 106, end: 109 } });
  });
  it("couper et supprimer (sélection multiple)", async () => {
    const { splitAt } = await import("./timeline");
    expect(splitAt(data.plan, mo, { track: "overlays", id: "0", ids: ["0"] }, 103)).toEqual({ type: "setList", key: "overlays",
      items: [{ ...ov, end: 103 }, { ...ov, start: 103 }, mo.overlays![1]] });
    expect(deleteSelection({ track: "overlays", id: "0", ids: ["0", "1"] }, items, mo)).toEqual({ type: "setList", key: "overlays", items: [] });
    expect(selectTrack("overlays", buildItems(data, mo))).toEqual({ track: "overlays", id: "0", ids: ["0", "1"] });
  });
});

describe("piste des incrustations : images", () => {
  it("un bloc d'image affiche le nom du fichier", () => {
    const mo = { ...m, framing: [], overlays: [{ start: 101, end: 105, dst: [800, 40, 240, 120], asset: "logo.png", fade: 0.5 },
      { start: 101, end: 105, src: [0, 0, 1, 1], dst: [0, 0, 100, 100] }] } as unknown as Montage;
    const items = buildItems(data, mo).filter((i) => i.track === "overlays");
    expect(items.map((i) => [i.label, i.labelKey])).toEqual([["logo.png", undefined], ["", "editor.timeline.overlayItem"]]);
    expect(items[0].resizable).toBe(true);
  });
});
