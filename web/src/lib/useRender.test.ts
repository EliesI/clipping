import { act, cleanup, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { nextRenderStep, useRender } from "./useRender";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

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

describe("useRender", () => {
  it("prévient une fois quand un rendu qui a analysé de nouvelles bornes est terminé (données de l'éditeur à recharger)", async () => {
    vi.useFakeTimers();
    const statuses = [
      st([["analyze", "running", null]]),
      st([["analyze", "done", null], ["render", "done", null], ["qa", "done", null]], "/clips/1/render?template=classic"),
    ];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(
      url.includes("/montage/render") ? { id: 0 } : statuses.shift() ?? statuses[0]), { status: 200 })));
    const onAnalyzed = vi.fn();
    const { result } = renderHook(() => useRender(1, onAnalyzed));
    await act(async () => { await result.current.start(); });
    await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
    expect(onAnalyzed).not.toHaveBeenCalled();
    await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
    expect(result.current.step?.label).toBe("Terminé");
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(onAnalyzed).toHaveBeenCalledTimes(1);
    cleanup(); vi.useRealTimers(); vi.unstubAllGlobals();
  });
});
