import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";

let pathname = "/app/clips";
vi.mock("@/i18n/navigation", () => ({
  usePathname: () => pathname,
  useRouter: () => ({ replace: vi.fn() }),
  Link: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={String(href)} {...rest}>{children}</a>,
}));
vi.mock("next/navigation", () => ({ useParams: () => ({ locale: "fr" }), useSearchParams: () => new URLSearchParams() }));

import AppShell from "./AppShell";

afterEach(() => { cleanup(); pathname = "/app/clips"; document.cookie = "sidebar=; max-age=0; path=/"; });

const shell = (collapsed = false) => render(
  <NextIntlClientProvider locale="fr" messages={fr}>
    <AppShell email="moi@ex.fr" productName="ClipFactory" theme="system" initialCollapsed={collapsed}><p>contenu</p></AppShell>
  </NextIntlClientProvider>);

it("tiroir : le bouton Menu l'ouvre, focus sur l'entrée courante (pas sur une entrée « bientôt »)", () => {
  shell();
  fireEvent.click(screen.getByRole("button", { name: "Menu" }));
  const dialog = screen.getByRole("dialog");
  expect(document.activeElement?.getAttribute("aria-current")).toBe("page");
  expect(dialog.contains(document.activeElement)).toBe(true);
  expect(screen.getByRole("button", { name: "Fermer le menu" })).toBeTruthy();
});

it("replier la barre écrit le cookie sidebar=collapsed", () => {
  shell();
  fireEvent.click(screen.getByRole("button", { name: "Replier la barre latérale" }));
  expect(document.cookie).toContain("sidebar=collapsed");
  expect(document.querySelector("aside")?.getAttribute("data-collapsed")).toBe("true");
});

it("le contenu est dans main, largeur limitée", () => {
  shell(true);
  expect(screen.getByRole("main").className).toContain("max-w-screen-xl");
  expect(screen.getByRole("button", { name: "Déplier la barre latérale" })).toBeTruthy();
});

it("éditeur : contenu en plein écran (sans largeur max ni marge), barre latérale toujours là", () => {
  pathname = "/app/clips/13/edit";
  shell();
  const main = screen.getByRole("main");
  expect(main.className).not.toContain("max-w-screen-xl");
  expect(main.className).not.toMatch(/\bpy-6\b/);
  expect(main.getAttribute("data-full-bleed")).toBe("true");
  expect(screen.getByRole("button", { name: "Menu" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Replier la barre latérale" })).toBeTruthy();
});
