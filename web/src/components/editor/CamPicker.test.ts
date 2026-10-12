import { describe, expect, it } from "vitest";
import { camRect } from "@/lib/framing";
import { aspectBox, centerBox, resizeBox, shownBox, storedBox } from "./CamPicker";

describe("zone webcam : le cadre montre ce qui sera rendu", () => {
  it.each([[[100, 200, 480, 270]], [[16, 266, 304, 171]], [[1500, 40, 400, 225]]])("zone %j enregistrée puis rendue à l'identique (± 1 px)", (rect) => {
    const rendered = camRect(storedBox(rect, 1920, 1080), 1920, 1080, 1080, 608);
    rendered.forEach((v, i) => expect(Math.abs(v - rect[i])).toBeLessThanOrEqual(1));
  });
  it("une zone détectée d'un autre format s'affiche réduite à la partie rendue", () => {
    expect(shownBox([0, 0, 400, 400], 1920, 1080, 608)).toEqual(camRect([0, 0, 400, 400], 1920, 1080, 1080, 608));
  });
  it("la zone enregistrée reste dans l'image", () => {
    const [x, y, w, h] = storedBox([0, 0, 480, 270], 1920, 1080);
    expect(x).toBeGreaterThanOrEqual(0); expect(y).toBeGreaterThanOrEqual(0);
    expect(x + w).toBeLessThanOrEqual(1920); expect(y + h).toBeLessThanOrEqual(1080);
  });
});

describe("sélecteur de source", () => {
  it("format verrouillé : le cadre garde le format de la zone, dans l'image", () => {
    expect(resizeBox([100, 100, 160, 90], 160, 0, 16 / 9, 1920, 1080, 16)).toEqual([100, 100, 320, 180]);
    const [x, y, w, h] = resizeBox([1800, 1000, 64, 36], 500, 0, 16 / 9, 1920, 1080, 16);
    expect([x, y, w, h]).toEqual([1800, 1000, 120, 68]);   // borné au bord droit, format gardé
    expect(resizeBox([0, 0, 100, 100], -500, 0, 0.5, 1920, 1080, 16)).toEqual([0, 0, 16, 32]);
  });
  it("libre : largeur et hauteur séparées, au moins 16 px", () => {
    expect(resizeBox([100, 100, 160, 90], 40, 210, null, 1920, 1080, 16)).toEqual([100, 100, 200, 300]);
    expect(resizeBox([100, 100, 160, 90], -500, 5000, null, 1920, 1080, 16)).toEqual([100, 100, 16, 980]);
  });
  it("cadre de départ : la source actuelle au format de la zone, sinon le tiers central", () => {
    expect(aspectBox([0, 0, 1920, 1080], 0.5625, 1920, 1080)).toEqual([656, 0, 608, 1080]);
    expect(aspectBox(null, 2, 1920, 1080)).toEqual([0, 60, 1920, 960]);
    expect(centerBox(1920, 1080)).toEqual([640, 360, 640, 360]);
  });
});
