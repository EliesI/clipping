import { afterEach, describe, expect, it, vi } from "vitest";
import { revertToOriginal } from "./revert";

afterEach(() => vi.unstubAllGlobals());

describe("revertToOriginal", () => {
  it("efface le montage (version courante) puis relance le rendu d'origine", async () => {
    const calls: { url: string; method: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
      calls.push({ url, method: String(init.method), body: init.body ? JSON.parse(String(init.body)) : null });
      return new Response(JSON.stringify(url.endsWith("/render") ? { id: 9, kind: "render", state: "pending" } : { version: 4 }),
                          { status: url.endsWith("/render") ? 202 : 200 });
    }));
    await revertToOriginal(12, 3, true);
    expect(calls.map((c) => [c.method, c.url])).toEqual([["PUT", "/backend/clips/12/montage"], ["POST", "/backend/clips/12/montage/render"]]);
    expect(calls[0].body).toMatchObject({ version: 3, montage: null });
  });
  it("sans rendu de montage à défaire : pas de nouveau rendu", async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify({ version: 1 }), { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    await revertToOriginal(12, 0, false);
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});
