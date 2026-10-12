import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, ConflictError, RenderLimitError, TooBigError, ValidationError, apiFetch, startRender, navigation, previewAss, saveMontage, uploadAsset } from "./api";

afterEach(() => vi.restoreAllMocks());

function reply(status: number, body: unknown) {
  return vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(typeof body === "string" ? body : JSON.stringify(body), { status }),
  );
}

describe("api", () => {
  it("renvoie la nouvelle version", async () => {
    reply(200, { version: 3 });
    await expect(saveMontage(7, 2, null)).resolves.toEqual({ version: 3 });
  });
  it("signale un conflit de version", async () => {
    reply(409, { detail: "version 2 périmée" });
    await expect(saveMontage(7, 2, null)).rejects.toBeInstanceOf(ConflictError);
  });
  it("remonte les messages de validation", async () => {
    reply(422, { detail: ["la durée du clip doit être entre 5 et 180 s"] });
    await expect(saveMontage(7, 2, null)).rejects.toMatchObject({ messages: ["la durée du clip doit être entre 5 et 180 s"] });
    expect(new ValidationError(["x"])).toBeInstanceOf(Error);
  });
  it("erreur HTTP : statut et messages de l'API ; corps illisible : statut seul, sans texte en français", async () => {
    reply(404, { detail: "clip introuvable" });
    await expect(startRender(7)).rejects.toMatchObject({ status: 404, messages: ["clip introuvable"] });
    reply(500, "boum");
    await expect(startRender(7)).rejects.toMatchObject({ status: 500, messages: ["HTTP 500"] });
    await expect(startRender(7)).rejects.toBeInstanceOf(ApiError);
  });
  it("rendu refusé à la limite des rendus du clip (409 render_limit) ; autre 409 : conflit ordinaire", async () => {
    reply(409, { detail: { code: "render_limit" } });
    await expect(startRender(7)).rejects.toBeInstanceOf(RenderLimitError);
    reply(409, { detail: "rendu déjà en cours" });
    const e = await startRender(7).catch((x) => x);
    expect(e).toBeInstanceOf(ConflictError);
    expect(e).not.toBeInstanceOf(RenderLimitError);
    expect(e.messages).toEqual(["rendu déjà en cours"]);
  });
  it("aperçu indisponible tant que les bornes ne sont pas analysées", async () => {
    reply(409, { detail: "…" });
    await expect(previewAss(7, {} as never)).rejects.toMatchObject({ status: 409 });
  });
  it("renvoie l'ASS, la hauteur du bandeau titre et les phrases", async () => {
    const phrases = [{ kind: "subtitle", words: [3, 4], start: 1, end: 2 }];
    const spy = reply(200, { ass: "[Script Info]", band: 236, phrases });
    await expect(previewAss(7, {} as never)).resolves.toEqual({ ass: "[Script Info]", band: 236, phrases, boxes: {} });
    expect(String(spy.mock.calls[0][0])).toMatch(/\/clips\/7\/montage\/preview$/);
    reply(200, { ass: "[Script Info]" });
    await expect(previewAss(7, {} as never)).resolves.toEqual({ ass: "[Script Info]", band: 0, phrases: [], boxes: {} });
  });
  it("refuse avant l'envoi un fichier trop gros (le relais de Next couperait le corps)", async () => {
    const spy = reply(200, { name: "x", kind: "audio", duration: 1 });
    const big = (name: string, size: number) => {
      const f = new File(["x"], name);
      Object.defineProperty(f, "size", { value: size });
      return f;
    };
    await expect(uploadAsset(7, big("m.wav", 51 * 1024 * 1024))).rejects.toMatchObject({ kind: "audio" });
    await expect(uploadAsset(7, big("b.mp4", 201 * 1024 * 1024))).rejects.toMatchObject({ kind: "visual" });
    await expect(uploadAsset(7, big("b.mp4", 201 * 1024 * 1024))).rejects.toBeInstanceOf(TooBigError);
    expect(spy).not.toHaveBeenCalled();
    await expect(uploadAsset(7, big("m.wav", 49 * 1024 * 1024))).resolves.toMatchObject({ kind: "audio" });
  });
});

describe("apiFetch", () => {
  it.each([
    ["/en/app/clips/3/edit?x=1", "/en/login?suite=%2Fen%2Fapp%2Fclips%2F3%2Fedit%3Fx%3D1"],
    ["/fr/app/clips/3/edit", "/fr/connexion?suite=%2Ffr%2Fapp%2Fclips%2F3%2Fedit"],
    ["/clips/3/edit", "/fr/connexion?suite=%2Fclips%2F3%2Fedit"],
  ])("sur 401 depuis %s, renvoie vers la connexion localisée", async (page, expected) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 401 })));
    window.history.pushState({}, "", page);
    const go = vi.spyOn(navigation, "go").mockImplementation(() => {});
    await expect(apiFetch("/backend/clips/3/editor")).rejects.toThrow("session expirée");
    expect(go).toHaveBeenCalledWith(expected);
    go.mockRestore();
    vi.unstubAllGlobals();
  });
});
