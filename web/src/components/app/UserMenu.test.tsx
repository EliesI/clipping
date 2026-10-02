import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";

vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));
const go = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", () => ({ BACKEND: "/backend", navigation: { go } }));

import UserMenu, { initials } from "./UserMenu";

afterEach(() => { cleanup(); vi.clearAllMocks(); vi.unstubAllGlobals(); });

it("initiales tirées de l'e-mail", () => {
  expect(initials("jean.dupont@ex.fr")).toBe("JD");
  expect(initials("elies@ex.fr")).toBe("EL");
  expect(initials("x@ex.fr")).toBe("X");
});

it("se déconnecter : POST /backend/auth/logout puis retour à l'accueil de la langue", async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", fetchMock);
  render(<NextIntlClientProvider locale="fr" messages={fr}><UserMenu email="un.e-mail.tres.long@exemple.fr" /></NextIntlClientProvider>);
  const trigger = screen.getByRole("button", { name: /Compte/ });
  fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false });
  const email = await screen.findByText("un.e-mail.tres.long@exemple.fr");
  expect(email.getAttribute("title")).toBe("un.e-mail.tres.long@exemple.fr");
  expect(email.className).toContain("truncate");
  expect(screen.getByRole("menuitem", { name: "Paramètres" })).toBeTruthy();
  fireEvent.click(screen.getByRole("menuitem", { name: "Se déconnecter" }));
  await waitFor(() => expect(go).toHaveBeenCalledWith("/fr"));
  expect(fetchMock).toHaveBeenCalledWith("/backend/auth/logout", expect.objectContaining({ method: "POST" }));
});
