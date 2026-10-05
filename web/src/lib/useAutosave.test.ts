import { StrictMode } from "react";
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAutosave } from "./useAutosave";
import type { Montage } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const base: Montage = { trim: { start: 0, end: 10 }, framing: [], words: {}, style: { template: "classic", overrides: {} },
  title: {}, hook_keyword: null, bands: [], broll: [], music: [], voice_volume: 1, cuts: [] };

let puts: { version: number; montage: string; keepalive: boolean; resolve: (r: Response) => void; reject: (e: Error) => void }[];
let inFlightMax: number;
let inFlight: number;

beforeEach(() => {
  vi.useFakeTimers();
  puts = []; inFlight = 0; inFlightMax = 0;
  vi.stubGlobal("fetch", vi.fn((_url: string, init: RequestInit) => new Promise<Response>((resolve, reject) => {
    inFlight++; inFlightMax = Math.max(inFlightMax, inFlight);
    puts.push({ version: JSON.parse(String(init.body)).version, montage: JSON.stringify(JSON.parse(String(init.body)).montage),
      keepalive: !!init.keepalive, resolve: (r) => { inFlight--; resolve(r); }, reject: (e) => { inFlight--; reject(e); } });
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

  it("retente seul après une erreur passagère, avec un délai croissant, mais pas après un refus", async () => {
    const { result, rerender } = renderHook(({ m }) => useAutosave(1, m, 3), { initialProps: { m: base } });
    const edited = { ...base, voice_volume: 0.5 };
    rerender({ m: edited });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    await act(async () => { puts[0].reject(new TypeError("Failed to fetch")); await vi.advanceTimersByTimeAsync(0); });
    expect(result.current.state).toBe("error");
    await act(async () => { await vi.advanceTimersByTimeAsync(1999); });
    expect(puts).toHaveLength(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    expect(puts).toHaveLength(2);
    expect(puts[1].montage).toBe(JSON.stringify(edited));
    await act(async () => { puts[1].resolve(new Response("{}", { status: 500 })); await vi.advanceTimersByTimeAsync(0); });
    await act(async () => { await vi.advanceTimersByTimeAsync(3999); });
    expect(puts).toHaveLength(2);                 // deuxième délai : 4 s
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    expect(puts).toHaveLength(3);
    await act(async () => { puts[2].resolve(ok(4)); await vi.advanceTimersByTimeAsync(0); });
    expect(result.current.state).toBe("saved");
    expect(result.current.saved).toBe(edited);

    rerender({ m: { ...base, voice_volume: 0.1 } });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    await act(async () => { puts[3].resolve(new Response(JSON.stringify({ detail: ["x"] }), { status: 422 })); await vi.advanceTimersByTimeAsync(0); });
    await act(async () => { await vi.advanceTimersByTimeAsync(60000); });
    expect(result.current.state).toBe("invalid");
    expect(puts).toHaveLength(4);
  });

  it("avertit avant de quitter tant qu'une retouche n'est pas enregistrée", async () => {
    const { rerender } = renderHook(({ m }) => useAutosave(1, m, 3), { initialProps: { m: base } });
    const leave = () => { const ev = new Event("beforeunload", { cancelable: true }); window.dispatchEvent(ev); return ev.defaultPrevented; };
    expect(leave()).toBe(false);
    rerender({ m: { ...base, voice_volume: 0.5 } });
    expect(leave()).toBe(true);                  // en attente des 2 s
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(leave()).toBe(true);                  // PUT en vol
    await act(async () => { puts[0].resolve(ok(4)); await vi.advanceTimersByTimeAsync(0); });
    expect(leave()).toBe(false);
  });

  it("envoie tout de suite (keepalive) quand la page est masquée ou fermée", async () => {
    const { rerender } = renderHook(({ m }) => useAutosave(1, m, 3), { initialProps: { m: base } });
    rerender({ m: { ...base, voice_volume: 0.5 } });
    await act(async () => { window.dispatchEvent(new Event("pagehide")); await vi.advanceTimersByTimeAsync(0); });
    expect(puts).toHaveLength(1);
    expect(puts[0].keepalive).toBe(true);
    await act(async () => { puts[0].resolve(ok(4)); await vi.advanceTimersByTimeAsync(0); });
    rerender({ m: { ...base, voice_volume: 0.2 } });
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    await act(async () => { document.dispatchEvent(new Event("visibilitychange")); await vi.advanceTimersByTimeAsync(0); });
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
    expect(puts).toHaveLength(2);
    expect(puts[1].keepalive && puts[1].version === 4).toBe(true);
  });
});
