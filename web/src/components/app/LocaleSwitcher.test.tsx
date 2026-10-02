import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

const router = vi.hoisted(() => ({ replace: vi.fn() }));
vi.mock("@/i18n/navigation", () => ({ usePathname: () => "/app/clips/[id]", useRouter: () => router }));
vi.mock("next/navigation", () => ({
  useParams: () => ({ locale: "fr", id: "12" }),
  useSearchParams: () => new URLSearchParams("etat=ready"),
}));
vi.mock("next-intl", () => ({ useLocale: () => "fr" }));

import LocaleSwitcher from "./LocaleSwitcher";

afterEach(() => { cleanup(); vi.clearAllMocks(); vi.unstubAllGlobals(); });

it("bascule vers l'anglais sur la même page en gardant params et query", () => {
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  render(<LocaleSwitcher label="Langue" signedIn={false} />);
  expect(screen.getByRole("group", { name: "Langue" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "FR" }).getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(screen.getByRole("button", { name: "EN" }));
  expect(router.replace).toHaveBeenCalledWith(
    { pathname: "/app/clips/[id]", params: { id: "12" }, query: { etat: "ready" } }, { locale: "en" });
  expect(fetchMock).not.toHaveBeenCalled();
});

it("connecté : enregistre la langue du compte", () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", fetchMock);
  render(<LocaleSwitcher label="Langue" signedIn />);
  fireEvent.click(screen.getByRole("button", { name: "EN" }));
  expect(fetchMock).toHaveBeenCalledWith("/backend/me", expect.objectContaining({
    method: "PATCH", body: JSON.stringify({ locale: "en" }) }));
});

it("cliquer sur la langue courante ne fait rien", () => {
  render(<LocaleSwitcher label="Langue" signedIn={false} />);
  fireEvent.click(screen.getByRole("button", { name: "FR" }));
  expect(router.replace).not.toHaveBeenCalled();
});
