import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";

const router = vi.hoisted(() => ({ replace: vi.fn() }));
const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
vi.mock("@/i18n/navigation", () => ({ usePathname: () => "/app/settings", useRouter: () => router }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams("onglet=profile") }));

import ProfileForm from "./ProfileForm";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

const view = () => render(
  <NextIntlClientProvider locale="fr" messages={fr}><ProfileForm email="a@b.fr" /></NextIntlClientProvider>);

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
