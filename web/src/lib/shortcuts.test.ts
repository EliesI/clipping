import { describe, expect, it } from "vitest";
import { focusOriginListeners, isFieldTarget, isScrollRegionTarget, shortcutFor } from "./shortcuts";

const k = (key: string, mods: Partial<{ ctrlKey: boolean; metaKey: boolean; shiftKey: boolean; altKey: boolean }> = {}) =>
  ({ key, ctrlKey: false, metaKey: false, shiftKey: false, altKey: false, ...mods });
const free = { inField: false, dragging: false };

describe("raccourcis", () => {
  it("lecture, image par image, coupe", () => {
    expect(shortcutFor(k(" "), free)).toBe("play");
    expect(shortcutFor(k("ArrowLeft"), free)).toBe("prev");
    expect(shortcutFor(k("ArrowRight"), free)).toBe("next");
    expect(shortcutFor(k("c"), free)).toBe("cut");
    expect(shortcutFor(k("x"), free)).toBe("reframe");
    expect(["j", "k", "l", "i", "o", "m", "arrowup", "arrowdown"].map((key) => shortcutFor(k(key), free)))
      .toEqual(["rewind", "pause", "faster", "markIn", "markOut", "marker", "prevEdit", "nextEdit"]);
    expect(shortcutFor(k("arrowright", { shiftKey: true }), free)).toBe("fwd1s");
    expect(shortcutFor(k("c", { ctrlKey: true }), free)).toBeNull();   // copier, pas couper
  });
  it("annuler, rétablir par Ctrl+Y ou Ctrl+Maj+Z", () => {
    expect(shortcutFor(k("z", { ctrlKey: true }), free)).toBe("undo");
    expect(shortcutFor(k("y", { ctrlKey: true }), free)).toBe("redo");
    expect(shortcutFor(k("Z", { ctrlKey: true, shiftKey: true }), free)).toBe("redo");
    expect(shortcutFor(k("z", { metaKey: true }), free)).toBe("undo");
  });
  it("rien dans un champ ; pas d'annulation pendant un glisser", () => {
    expect(shortcutFor(k(" "), { inField: true, dragging: false })).toBeNull();
    expect(shortcutFor(k("z", { ctrlKey: true }), { inField: true, dragging: false })).toBeNull();
    expect(shortcutFor(k("z", { ctrlKey: true }), { inField: false, dragging: true })).toBeNull();
    expect(shortcutFor(k("y", { ctrlKey: true }), { inField: false, dragging: true })).toBeNull();
  });
});

describe("cibles qui gardent leurs touches", () => {
  const el = (html: string) => { document.body.innerHTML = html; return document.querySelector("[data-t]"); };
  it.each([
    ['<input data-t>'], ['<textarea data-t></textarea>'], ['<select data-t></select>'],
    ['<button role="combobox" data-t></button>'], ['<button role="switch" data-t></button>'],
    ['<div role="listbox"><div role="option" data-t></div></div>'], ['<div role="option"><span data-t></span></div>'],
    ['<div role="tablist"><button role="tab" data-t></button></div>'],
  ])("%s : raccourcis ignorés", (html) => expect(isFieldTarget(el(html))).toBe(true));
  it.each([['<button data-t></button>'], ['<div data-t></div>']])("%s : raccourcis actifs", (html) =>
    expect(isFieldTarget(el(html))).toBe(false));
  it("aucune cible", () => expect(isFieldTarget(null)).toBe(false));
});

describe("zone défilante au clavier (timeline)", () => {
  const el = (html: string) => { document.body.innerHTML = html; return document.querySelector("[data-t]"); };
  const region = { inField: false, dragging: false, inScrollRegion: true };
  it("les flèches font défiler la zone, les autres raccourcis restent actifs", () => {
    expect(shortcutFor(k("ArrowLeft"), region)).toBeNull();
    expect(shortcutFor(k("ArrowRight"), region)).toBeNull();
    expect(shortcutFor(k(" "), region)).toBe("play");
    expect(shortcutFor(k("c"), region)).toBe("cut");
    expect(shortcutFor(k("z", { ctrlKey: true }), region)).toBe("undo");
  });
  it("cible dans la zone ou la zone elle-même", () => {
    expect(isScrollRegionTarget(el('<div data-arrow-scroll tabindex="0" data-t></div>'))).toBe(true);
    expect(isScrollRegionTarget(el('<div data-arrow-scroll><div data-t></div></div>'))).toBe(true);
    expect(isScrollRegionTarget(el('<div data-scroll-x><div data-t></div></div>'))).toBe(false);
    expect(isScrollRegionTarget(null)).toBe(false);
  });
});

describe("timeline : clic ou clavier", () => {
  const region = () => {
    document.body.innerHTML = '<button id="avant">avant</button><div data-arrow-scroll tabindex="0"><div data-t></div></div>';
    const el = document.querySelector<HTMLElement>("[data-arrow-scroll]")!;
    for (const [type, fn] of Object.entries(focusOriginListeners)) el.addEventListener(type, fn as EventListener);
    return el;
  };
  it("focus donné par un clic : les flèches restent à l'image par image", () => {
    const el = region();
    el.dispatchEvent(new Event("pointerdown", { bubbles: true }));
    el.focus();
    expect(isScrollRegionTarget(el)).toBe(false);
  });
  it("focus donné au clavier (Tab) : les flèches font défiler", () => {
    const el = region();
    el.focus();
    expect(isScrollRegionTarget(el)).toBe(true);
  });
  it("clic puis sortie puis retour au clavier : défilement", () => {
    const el = region();
    el.dispatchEvent(new Event("pointerdown", { bubbles: true }));
    el.focus();
    document.getElementById("avant")!.focus();
    el.focus();
    expect(isScrollRegionTarget(el)).toBe(true);
  });
});

describe("suppression de la sélection", () => {
  it("Suppr et Retour arrière suppriment, sauf dans un champ", () => {
    expect(shortcutFor({ key: "Delete" } as KeyboardEvent, { inField: false, dragging: false })).toBe("delete");
    expect(shortcutFor({ key: "Backspace" } as KeyboardEvent, { inField: false, dragging: false })).toBe("delete");
    expect(shortcutFor({ key: "Delete" } as KeyboardEvent, { inField: true, dragging: false })).toBeNull();
  });
});

describe("fenêtre ouverte", () => {
  it("les touches d'une fenêtre (zone webcam) ne pilotent pas l'éditeur", () => {
    const dialog = document.createElement("div");
    dialog.setAttribute("role", "dialog");
    const box = document.createElement("div");
    dialog.appendChild(box);
    expect(isFieldTarget(box)).toBe(true);
  });
});
