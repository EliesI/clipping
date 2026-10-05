import { describe, expect, it } from "vitest";
import { camRect } from "@/lib/framing";
import { shownBox, storedBox } from "./CamPicker";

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
