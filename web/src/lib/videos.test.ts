import { afterEach, expect, it, vi } from "vitest";
import { AddVideoError, addVideo, fetchQuote, MAX_UPLOAD, prechecks, probeUrl, type ProposedMoment, uploadFile } from "./videos";

afterEach(() => vi.unstubAllGlobals());
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

it("aperçu d'un lien ; erreur traduite par son code", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(200, { url: "u", title: "t", channel: null, duration_s: 60,
    thumbnail: null, profile: "default" })));
  expect((await probeUrl("https://x.y")).duration_s).toBe(60);
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(422, { detail: { code: "private" } })));
  await expect(probeUrl("https://x.y")).rejects.toMatchObject({ code: "private" });
});

it("envoi en parties : progression, puis fin de l'envoi", async () => {
  const calls: [string, RequestInit | undefined][] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push([url, init]);
    if (url === "/backend/me/uploads") return json(201, { upload_id: "a.mp4", part_size: 4, parts: 3 });
    if (url.includes("/parts/")) return new Response(null, { status: 204 });
    return json(200, { upload_id: "a.mp4", filename: "v.mp4", duration_s: 12 });
  }));
  const progress: number[] = [];
  const file = new File(["0123456789"], "v.mp4", { type: "video/mp4" });
  const done = await uploadFile(file, (f) => progress.push(f));
  expect(done.duration_s).toBe(12);
  expect(calls.map((c) => c[0])).toEqual(["/backend/me/uploads", "/backend/me/uploads/a.mp4/parts/1",
    "/backend/me/uploads/a.mp4/parts/2", "/backend/me/uploads/a.mp4/parts/3", "/backend/me/uploads/a.mp4/complete"]);
  expect((calls[3][1]?.body as Blob).size).toBe(2);                 // dernière partie : le reste
  expect(progress).toEqual([0, 1 / 3, 2 / 3, 1]);
});

it("refus avant l'envoi : format et taille", async () => {
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  await expect(uploadFile(new File(["x"], "v.avi"), () => {})).rejects.toMatchObject({ code: "bad_format" });
  const huge = new File(["x"], "v.mp4");
  Object.defineProperty(huge, "size", { value: MAX_UPLOAD + 1 });
  await expect(uploadFile(huge, () => {})).rejects.toMatchObject({ code: "too_big" });
  expect(fetchMock).not.toHaveBeenCalled();
});

it("partie en échec réseau : une nouvelle tentative, puis upload_failed", async () => {
  let attempts = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url === "/backend/me/uploads") return json(201, { upload_id: "a.mp4", part_size: 10, parts: 1 });
    attempts += 1;
    throw new TypeError("réseau coupé");
  }));
  await expect(uploadFile(new File(["x"], "v.mp4"), () => {})).rejects.toMatchObject({ code: "upload_failed" });
  expect(attempts).toBe(2);
});

it("ajout : 402 garde le besoin, le solde et l'unité ; 422 sans code → bad_range", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(402, { detail: { code: "insufficient_credits", needed: 125,
    available: 40, unit: "minutes" } })));
  await expect(addVideo({ url: "u", profile: "default" })).rejects.toMatchObject(
    { code: "insufficient_credits", needed: 125, available: 40, unit: "minutes" });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(402, { detail: { code: "insufficient_credits", needed: 1,
    available: 0, unit: "clips" } })));
  await expect(addVideo({ url: "u", profile: "default" })).rejects.toEqual(
    new AddVideoError("insufficient_credits", 1, 0, "clips"));
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(422, { detail: [{ loc: ["body", "start_s"], msg: "x" }] })));
  await expect(addVideo({ url: "u", profile: "default", start_s: -1 })).rejects.toMatchObject({ code: "bad_range" });
});

it("devis de la recherche : minutes d'analyse, secondes arrondies au-dessus", async () => {
  const fetchMock = vi.fn().mockResolvedValue(json(200, { minutes: 126, clip_credits: 1, left_minutes: 240 }));
  vi.stubGlobal("fetch", fetchMock);
  expect(await fetchQuote(7500.2)).toEqual({ minutes: 126, clip_credits: 1, left_minutes: 240 });
  expect(fetchMock.mock.calls[0][0]).toBe("/backend/me/preanalysis/quote?seconds=7501");
});

it("pré-cochés : du plus fort au moins fort, jamais plus que le solde de clips", () => {
  const m = (id: number, potential: number, prechecked = true) => ({ id, potential, prechecked }) as ProposedMoment;
  const moments = [m(1, 40), m(2, 90), m(3, 70), m(4, 99, false)];
  const pot = (total: number) => ({ monthly: total, pack: 0, total, quota: 30 });
  expect([...prechecks(moments, 1, { unlimited: false, clips: pot(2) })]).toEqual([2, 3]);
  expect([...prechecks(moments, 1, { unlimited: false, clips: pot(0) })]).toEqual([]);
  expect([...prechecks(moments, 1, { unlimited: true, clips: pot(0) })]).toEqual([2, 3, 1]);
  expect([...prechecks(moments, 1, null)]).toEqual([2, 3, 1]);
});
