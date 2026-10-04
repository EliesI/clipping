import { afterEach, expect, it, vi } from "vitest";
import { act, cleanup, render } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";

const fetchProgress = vi.hoisted(() => vi.fn());
vi.mock("@/lib/progress", () => ({ fetchProgress }));
import SearchWait from "./SearchWait";

afterEach(() => { cleanup(); vi.useRealTimers(); fetchProgress.mockReset(); });

it("interroge toutes les 10 s, puis 30 s après 10 min, et s'arrête après 1 h", async () => {
  vi.useFakeTimers();
  fetchProgress.mockResolvedValue({ lots: [], searches: [{ video_id: 1, title: "x", elapsed_s: 0, eta_s: 100, pct: 0 }] });
  render(<NextIntlClientProvider locale="fr" messages={fr}><SearchWait videoId={1} fallback={null} /></NextIntlClientProvider>);
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  expect(fetchProgress).toHaveBeenCalledTimes(1);
  await act(async () => { await vi.advanceTimersByTimeAsync(10 * 60_000); });
  const at10 = fetchProgress.mock.calls.length;                  // ≈ 61 appels à 10 s
  await act(async () => { await vi.advanceTimersByTimeAsync(10 * 60_000); });
  expect(fetchProgress.mock.calls.length - at10).toBeLessThanOrEqual(21);   // ≈ 20 appels à 30 s
  await act(async () => { await vi.advanceTimersByTimeAsync(2 * 60 * 60_000); });
  const atEnd = fetchProgress.mock.calls.length;
  await act(async () => { await vi.advanceTimersByTimeAsync(60 * 60_000); });
  expect(fetchProgress.mock.calls.length).toBe(atEnd);             // arrêt
});
