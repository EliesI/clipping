import { StrictMode } from "react";
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAutosave } from "./useAutosave";
import type { Montage } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const base: Montage = { trim: { start: 0, end: 10 }, framing: [], words: {}, style: { template: "classic", overrides: {} },
  title: {}, hook_keyword: null, bands: [], broll: [], music: [], voice_volume: 1 };

let puts: { version: number; montage: string; resolve: (r: Response) => void }[];
let inFlightMax: number;
let inFlight: number;

beforeEach(() => {
  vi.useFakeTimers();
  puts = []; inFlight = 0; inFlightMax = 0;
  vi.stubGlobal("fetch", vi.fn((_url: string, init: RequestInit) => new Promise<Response>((resolve) => {
    inFlight++; inFlightMax = Math.max(inFlightMax, inFlight);
    puts.push({ version: JSON.parse(String(init.body)).version, montage: JSON.stringify(JSON.parse(String(init.body)).montage), resolve: (r) => { inFlight--; resolve(r); } });
  })));
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });

const ok = (version: number) => new Response(JSON.stringify({ version }), { status: 200 });

describe("useAutosave", () => {
  it("n'envoie rien à l'ouverture, même sous StrictMode", async () => {
    renderHook(() => useAutosave(1, base, 3), { wrapper: StrictMode });
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(puts).toHaveLength(0);
  });

  it("sérialise les enregistrements : un seul PUT en vol, version renvoyée, pas de conflit", async () => {
    const { result, rerender } = renderHook(({ m }) => useAutosave(1, m, 3), { initialProps: { m: base }, wrapper: StrictMode });
    rerender({ m: { ...base, voice_volume: 0.5 } });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(puts.map((p) => p.version)).toEqual([3]);
    // retouche pendant le PUT lent, son minuteur expire alors que le premier est toujours en vol
    rerender({ m: { ...base, voice_volume: 0.2 } });
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(puts).toHaveLength(1);
    await act(async () => { puts[0].resolve(ok(4)); await vi.advanceTimersByTimeAsync(0); });
    expect(puts.map((p) => p.version)).toEqual([3, 4]);
    await act(async () => { puts[1].resolve(ok(5)); await vi.advanceTimersByTimeAsync(0); });
    expect(inFlightMax).toBe(1);
    expect(result.current.state).toBe("saved");
    expect(result.current.version).toBe(5);
  });

  it("enregistre le retour au montage d'ouverture (annuler après un PUT réussi)", async () => {
    const { result, rerender } = renderHook(({ m }) => useAutosave(1, m, 3), { initialProps: { m: base }, wrapper: StrictMode });
    rerender({ m: { ...base, voice_volume: 0.5 } });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    await act(async () => { puts[0].resolve(ok(4)); await vi.advanceTimersByTimeAsync(0); });
    rerender({ m: base });   // même référence que le montage d'ouverture
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(puts.map((p) => p.version)).toEqual([3, 4]);
    expect(puts[1].montage).toBe(JSON.stringify(base));
    await act(async () => { puts[1].resolve(ok(5)); await vi.advanceTimersByTimeAsync(0); });
    expect(result.current.version).toBe(5);
  });

  it("expose le dernier montage enregistré (pour signaler une retouche en attente)", async () => {
    const { result, rerender } = renderHook(({ m }) => useAutosave(1, m, 3), { initialProps: { m: base } });
    expect(result.current.saved).toBe(base);
    const edited = { ...base, voice_volume: 0.5 };
    rerender({ m: edited });
    expect(result.current.saved).toBe(base);
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    await act(async () => { puts[0].resolve(ok(4)); await vi.advanceTimersByTimeAsync(0); });
    expect(result.current.saved).toBe(edited);
  });
});
