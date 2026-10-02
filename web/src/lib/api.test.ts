import { afterEach, describe, expect, it, vi } from "vitest";
import { ConflictError, ValidationError, previewAss, saveMontage } from "./api";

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
  it("aperçu indisponible tant que les bornes ne sont pas analysées", async () => {
    reply(409, { detail: "…" });
    await expect(previewAss(7, {} as never)).resolves.toBeNull();
  });
  it("renvoie l'ASS et la hauteur du bandeau titre", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("[Script Info]", { status: 200,
      headers: { "X-Title-Band": "236" } }));
    await expect(previewAss(7, {} as never)).resolves.toEqual({ ass: "[Script Info]", band: 236 });
    reply(200, "[Script Info]");
    await expect(previewAss(7, {} as never)).resolves.toEqual({ ass: "[Script Info]", band: 0 });
  });
});
