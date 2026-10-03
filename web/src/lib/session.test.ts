// @vitest-environment node
import { afterEach, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({ pathname: null as string | null, locale: "fr" }));
vi.mock("next/headers", () => ({
  cookies: async () => ({ toString: () => "session=x" }),
  headers: async () => new Headers(state.pathname ? { "x-pathname": state.pathname } : {}),
}));
vi.mock("next/navigation", () => ({
  redirect: vi.fn((url: string) => { throw new Error(`NEXT_REDIRECT ${url}`); }),
}));
vi.mock("next-intl/server", () => ({ getLocale: async () => state.locale }));

import { redirect } from "next/navigation";
import { apiGet, getUser } from "./session";

afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); state.pathname = null; state.locale = "fr"; });

const answer = (status: number, body: unknown = {}) =>
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status })));

it("apiGet : session expirée (401) → connexion, retour à la page demandée (navigation client sans la garde)", async () => {
  state.pathname = "/en/app/clips?etat=ready";
  state.locale = "en";
  answer(401);
  await expect(apiGet("/me/videos")).rejects.toThrow("NEXT_REDIRECT");
  expect(redirect).toHaveBeenCalledWith("/en/login?suite=%2Fen%2Fapp%2Fclips%3Fetat%3Dready");
});

it("apiGet : x-pathname forgé → retour à l'accueil du backoffice", async () => {
  state.pathname = "//evil.com";
  answer(401);
  await expect(apiGet("/me/videos")).rejects.toThrow("NEXT_REDIRECT");
  expect(redirect).toHaveBeenCalledWith("/fr/connexion?suite=%2Ffr%2Fapp");
});

it("apiGet : 200 et 404 rendus tels quels", async () => {
  answer(200, [1]);
  await expect(apiGet("/me/videos")).resolves.toEqual({ status: 200, data: [1] });
  answer(404);
  await expect(apiGet("/me/clips/9")).resolves.toEqual({ status: 404, data: null });
  expect(redirect).not.toHaveBeenCalled();
});

it("getUser (pages publiques) : 401 → null, sans redirection", async () => {
  answer(401);
  await expect(getUser()).resolves.toBeNull();
  expect(redirect).not.toHaveBeenCalled();
});
