import { describe, expect, it } from "vitest";
import { nextRenderStep } from "./useRender";

const st = (tasks: [string, string, string | null][], url: string | null = null) =>
  ({ tasks: tasks.map(([kind, state, error], id) => ({ id, kind, state, error })), render_url: url, warnings: [], qa_score: null });

describe("étapes du rendu", () => {
  it("affiche l'étape en cours", () => {
    expect(nextRenderStep(st([["analyze", "running", null]])).label).toBe("Analyse des nouvelles bornes…");
    expect(nextRenderStep(st([["analyze", "done", null], ["render", "running", null]])).label).toBe("Rendu…");
    expect(nextRenderStep(st([["render", "done", null], ["qa", "pending", null]])).label).toBe("Contrôle…");
  });
  it("termine avec le lien du rendu", () => {
    expect(nextRenderStep(st([["render", "done", null], ["qa", "done", null]], "/clips/1/render?template=classic")))
      .toEqual({ label: "Terminé", done: true, failed: null });
  });
  it("remonte l'erreur", () => {
    expect(nextRenderStep(st([["render", "failed", "fichier importé introuvable : a.mp3"]])).failed)
      .toBe("fichier importé introuvable : a.mp3");
  });
  it("propose le rendu pendant le contrôle, puis termine même si le contrôle échoue (simple avertissement)", () => {
    const url = "/clips/1/render?template=classic";
    expect(nextRenderStep(st([["render", "done", null], ["qa", "running", null]], url)))
      .toEqual({ label: "Contrôle…", done: false, failed: null });
    expect(nextRenderStep(st([["render", "done", null], ["qa", "failed", "planche illisible"]], url)))
      .toEqual({ label: "Terminé", done: true, failed: null });
  });
  it("le contrôle en échec sans rendu reste un échec", () => {
    expect(nextRenderStep(st([["render", "failed", "x"], ["qa", "failed", "y"]])).failed).toBe("x");
  });
});
