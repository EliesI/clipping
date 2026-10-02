import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";

const router = vi.hoisted(() => ({ replace: vi.fn(), refresh: vi.fn() }));
const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
vi.mock("@/i18n/navigation", () => ({ usePathname: () => "/app/settings", useRouter: () => router }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams("onglet=profile") }));

import ProfileForm from "./ProfileForm";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

const view = (displayName: string | null = null) => render(
  <NextIntlClientProvider locale="fr" messages={fr}>
    <ProfileForm email="a@b.fr" username="moi" displayName={displayName} />
  </NextIntlClientProvider>);
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

it("e-mail en lecture seule", () => {
  view();
  const input = screen.getByLabelText("E-mail") as HTMLInputElement;
  expect(input.value).toBe("a@b.fr");
  expect(input.readOnly).toBe(true);
});

it("changer la langue : PATCH /backend/me puis même page dans la nouvelle langue", async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  view();
  fireEvent.keyDown(screen.getByRole("combobox", { name: "Langue préférée" }), { key: "Enter" });
  fireEvent.click(await screen.findByRole("option", { name: "English" }));
  await waitFor(() => expect(router.replace).toHaveBeenCalled());
  expect(fetchMock).toHaveBeenCalledWith("/backend/me", expect.objectContaining({
    method: "PATCH", body: JSON.stringify({ locale: "en" }) }));
  expect(router.replace).toHaveBeenCalledWith({ pathname: "/app/settings", query: { onglet: "profile" } }, { locale: "en" });
});

it("échec de l'enregistrement : pas de changement de page", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 500 })));
  view();
  fireEvent.keyDown(screen.getByRole("combobox", { name: "Langue préférée" }), { key: "Enter" });
  fireEvent.click(await screen.findByRole("option", { name: "English" }));
  await waitFor(() => expect(toast.error).toHaveBeenCalled());
  expect(router.replace).not.toHaveBeenCalled();
});

it("pseudo et nom affiché pré-remplis ; pas de vérification de disponibilité pour le pseudo actuel", async () => {
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  view("Elies");
  expect((screen.getByLabelText("Pseudo") as HTMLInputElement).value).toBe("moi");
  expect((screen.getByLabelText("Nom affiché") as HTMLInputElement).value).toBe("Elies");
  await new Promise((r) => setTimeout(r, 450));
  expect(fetchMock).not.toHaveBeenCalled();
});

it("enregistrer : PATCH /backend/me (pseudo en minuscules, nom affiché vide → null), notification et rafraîchissement", async () => {
  const fetchMock = vi.fn(async (url: string) => url.includes("username-available")
    ? json({ available: true, reason: null }) : json({ username: "nouveau_pseudo", display_name: null }));
  vi.stubGlobal("fetch", fetchMock);
  view("Elies");
  fireEvent.change(screen.getByLabelText("Pseudo"), { target: { value: "Nouveau_Pseudo" } });
  fireEvent.change(screen.getByLabelText("Nom affiché"), { target: { value: "   " } });
  fireEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
  await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Profil enregistré"));
  expect(fetchMock).toHaveBeenCalledWith("/backend/me", expect.objectContaining({
    method: "PATCH", body: JSON.stringify({ username: "nouveau_pseudo", display_name: null }) }));
  expect(router.refresh).toHaveBeenCalled();
});

it("pseudo déjà pris (409) : erreur sous le champ, pas de notification de succès", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("username-available")
    ? json({ available: true, reason: null }) : json({ detail: { code: "username_taken" } }, 409)));
  view();
  fireEvent.change(screen.getByLabelText("Pseudo"), { target: { value: "pris" } });
  fireEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
  await waitFor(() => expect(screen.getByLabelText("Pseudo").getAttribute("aria-invalid")).toBe("true"));
  expect(screen.getByText("Ce pseudo est déjà pris")).toBeTruthy();
  expect(toast.success).not.toHaveBeenCalled();
});

it("formats invalides : erreurs sous les champs, sans appel à l'API", async () => {
  const fetchMock = vi.fn(async () => json({ available: false, reason: "invalid" }));
  vi.stubGlobal("fetch", fetchMock);
  view();
  fireEvent.change(screen.getByLabelText("Pseudo"), { target: { value: "_x" } });
  fireEvent.change(screen.getByLabelText("Nom affiché"), { target: { value: "x".repeat(60) } });
  fireEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
  await waitFor(() => expect(screen.getByText("Nom affiché trop long (50 caractères maximum)")).toBeTruthy());
  expect(screen.getByLabelText("Pseudo").getAttribute("aria-invalid")).toBe("true");
  expect(fetchMock).not.toHaveBeenCalledWith("/backend/me", expect.anything());
});
