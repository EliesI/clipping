import { describe, expect, it } from "vitest";
import { shortcutFor } from "./shortcuts";

const k = (key: string, mods: Partial<{ ctrlKey: boolean; metaKey: boolean; shiftKey: boolean; altKey: boolean }> = {}) =>
  ({ key, ctrlKey: false, metaKey: false, shiftKey: false, altKey: false, ...mods });
const free = { inField: false, dragging: false };

describe("raccourcis", () => {
  it("lecture, image par image, coupe", () => {
    expect(shortcutFor(k(" "), free)).toBe("play");
    expect(shortcutFor(k("ArrowLeft"), free)).toBe("prev");
    expect(shortcutFor(k("ArrowRight"), free)).toBe("next");
    expect(shortcutFor(k("c"), free)).toBe("cut");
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
