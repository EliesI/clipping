import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EMPTY_ASS } from "./api";
import { usePreviewAss } from "./usePreviewAss";
import type { Montage } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const base: Montage = { trim: { start: 0, end: 10 }, framing: [], words: {}, style: { template: "classic", overrides: {} },
  title: {}, hook_keyword: null, bands: [], broll: [], music: [], voice_volume: 1, cuts: [] };

let replies: Response[];
beforeEach(() => {
  vi.useFakeTimers();
  replies = [];
  vi.stubGlobal("fetch", vi.fn(async () => replies.shift()!));
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });

const json = (status: number, detail: unknown) => new Response(JSON.stringify({ detail }), { status });

describe("usePreviewAss", () => {
  it("vide les sous-titres de l'aperçu quand l'ASS ne peut pas être calculé (jamais d'anciens sous-titres décalés)", async () => {
    replies.push(new Response(JSON.stringify({ ass: "[Script Info]\nA", band: 200, phrases: [] }), { status: 200 }));
    const { result, rerender } = renderHook(({ m }) => usePreviewAss(1, m), { initialProps: { m: base } });
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    expect(result.current).toEqual({ ass: "[Script Info]\nA", band: 200, phrases: [], boxes: {}, notice: null });

    replies.push(json(409, "l'aperçu sera disponible après l'analyse des nouvelles bornes"));
    rerender({ m: { ...base, trim: { start: 0, end: 40 } } });
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    expect(result.current).toEqual({ ass: EMPTY_ASS, band: 0, phrases: [], boxes: {},
      notice: { key: "editor.preview.pending" } });

    replies.push(json(422, [{ msg: "durée invalide" }]));
    rerender({ m: { ...base, trim: { start: 0, end: 2 } } });
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    expect(result.current).toEqual({ ass: EMPTY_ASS, band: 0, phrases: [], boxes: {}, notice: { key: "editor.preview.invalid", values: { detail: "durée invalide" } } });

    replies.push(new Response("boum", { status: 500 }));
    rerender({ m: { ...base, trim: { start: 0, end: 3 } } });
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    expect(result.current?.ass).toBe(EMPTY_ASS);
    expect(result.current?.notice).toEqual({ key: "editor.preview.failed" });
  });
});

describe("usePreviewAss — survol rapide", () => {
  it("annule la requête précédente : l'aperçu finit sur le dernier montage", async () => {
    const signals: AbortSignal[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_u: string, init: RequestInit) => {
      signals.push(init.signal!);
      return new Response(JSON.stringify({ ass: `[Script Info]\n${signals.length}`, band: 0, phrases: [] }), { status: 200 });
    }));
    const { result, rerender } = renderHook(({ m }) => usePreviewAss(1, m, 80), { initialProps: { m: base } });
    await act(async () => { await vi.advanceTimersByTimeAsync(100); });
    rerender({ m: { ...base, style: { template: "minimal", overrides: {} } } });
    await act(async () => { await vi.advanceTimersByTimeAsync(100); });
    expect(signals[0].aborted).toBe(true);
    expect(result.current?.ass).toBe("[Script Info]\n2");
  });
});
