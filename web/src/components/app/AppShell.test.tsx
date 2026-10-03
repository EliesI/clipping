import { afterEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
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

const WIDTH = window.innerWidth;
afterEach(() => {
  cleanup(); pathname = "/app/clips"; document.cookie = "sidebar_state=; max-age=0; path=/";
  Object.defineProperty(window, "innerWidth", { value: WIDTH, configurable: true });
});

const shell = (defaultOpen = true) => render(
  <NextIntlClientProvider locale="fr" messages={fr}>
    <AppShell user={{ email: "moi@ex.fr", username: "moi", display_name: null }} theme="system" defaultOpen={defaultOpen}><p>contenu</p></AppShell>
  </NextIntlClientProvider>);
const sidebar = () => document.querySelector('[data-slot="sidebar"]') as HTMLElement;
const TOGGLE = "Afficher ou masquer la barre latérale";

it("ordinateur : le bouton de l'en-tête replie la barre en icônes et écrit le cookie sidebar_state", () => {
  shell();
  expect(sidebar().getAttribute("data-state")).toBe("expanded");
  const trigger = within(screen.getByRole("banner")).getByRole("button", { name: TOGGLE });
  expect(trigger.getAttribute("aria-expanded")).toBe("true");
  fireEvent.click(trigger);
  expect(sidebar().getAttribute("data-state")).toBe("collapsed");
  expect(sidebar().getAttribute("data-collapsible")).toBe("icon");
  expect(document.cookie).toContain("sidebar_state=false");
  expect(trigger.getAttribute("aria-expanded")).toBe("false");
});

it("defaultOpen=false (cookie lu côté serveur) : barre repliée dès le rendu ; Ctrl+B la déplie", () => {
  shell(false);
  expect(sidebar().getAttribute("data-state")).toBe("collapsed");
  fireEvent.keyDown(window, { key: "b", ctrlKey: true });
  expect(sidebar().getAttribute("data-state")).toBe("expanded");
  expect(document.cookie).toContain("sidebar_state=true");
});

it("le contenu est dans main, largeur limitée ; en-tête sans sélecteur de langue (Paramètres > Profil)", () => {
  shell();
  expect(screen.getByRole("main").className).toContain("max-w-screen-xl");
  expect(screen.getByRole("main").textContent).toBe("contenu");
  expect(screen.queryByRole("button", { name: /Langue/ })).toBeNull();
  expect(screen.getByRole("button", { name: "Thème" })).toBeTruthy();
  expect(screen.getByRole("navigation", { name: "Fil d'Ariane" }).textContent).toContain("Mes clips");
});

it("éditeur : contenu en plein écran (sans largeur max ni marge), barre latérale toujours là", () => {
  pathname = "/app/clips/13/edit";
  shell();
  const main = screen.getByRole("main");
  expect(main.className).not.toContain("max-w-screen-xl");
  expect(main.className).not.toMatch(/\bpy-6\b/);
  expect(main.getAttribute("data-full-bleed")).toBe("true");
  expect(sidebar()).toBeTruthy();
  expect(within(screen.getByRole("banner")).getByRole("button", { name: TOGGLE })).toBeTruthy();
});

it("mobile (< 768 px) : tiroir, focus sur l'entrée courante, fermeture traduite, un lien le referme", async () => {
  Object.defineProperty(window, "innerWidth", { value: 390, configurable: true });
  shell();
  await act(async () => {});
  fireEvent.click(within(screen.getByRole("banner")).getByRole("button", { name: TOGGLE }));
  const dialog = screen.getByRole("dialog", { name: "Menu" });
  expect(document.activeElement?.getAttribute("aria-current")).toBe("page");
  expect(dialog.contains(document.activeElement)).toBe(true);
  expect(screen.getByRole("button", { name: "Fermer le menu" })).toBeTruthy();
  fireEvent.click(screen.getByRole("link", { name: /Tableau de bord/ }));
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("mémorise la page quittée lors d'une navigation client (page concernée du retour d'aide)", () => {
  const tree = () => (
    <NextIntlClientProvider locale="fr" messages={fr}>
      <AppShell user={{ email: "moi@ex.fr", username: "moi", display_name: null }} theme="system" defaultOpen><p>contenu</p></AppShell>
    </NextIntlClientProvider>);
  window.history.replaceState(null, "", "/fr/app/clips/7?etat=ready");
  pathname = "/app/clips/[id]";
  const { rerender } = render(tree());
  window.history.replaceState(null, "", "/fr/app/help");
  pathname = "/app/help";
  rerender(tree());
  expect(sessionStorage.getItem("clipy:previous-page")).toBe("/fr/app/clips/7?etat=ready");
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});
