import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { SidebarProvider } from "@/components/ui/sidebar";
import { BRAND } from "@/config/brand";
import fr from "../../../messages/fr.json";
import en from "../../../messages/en.json";

const nav = vi.hoisted(() => ({ pathname: "/app/clips/[id]" }));
vi.mock("@/i18n/navigation", () => ({
  usePathname: () => nav.pathname,
  Link: ({ href, children, ...rest }: { href: string | { pathname: string; query?: Record<string, string> }; children: React.ReactNode }) => <a href={typeof href === "string" ? href : `${href.pathname}?${new URLSearchParams(href.query)}`} {...rest}>{children}</a>,
}));
const go = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", () => ({ BACKEND: "/backend", navigation: { go } }));

import AppSidebar from "./AppSidebar";
import type { Identity } from "@/lib/username";
import type { Balance } from "@/lib/billing";

afterEach(() => { cleanup(); nav.pathname = "/app/clips/[id]"; vi.clearAllMocks(); vi.unstubAllGlobals(); });

const ME: Identity = { email: "moi@ex.fr", username: "moi", display_name: null };

function renderSidebar({ open = true, messages = fr, locale = "fr" as "fr" | "en", user = ME, balance = null as Balance | null } = {}) {
  return render(
    <NextIntlClientProvider locale={locale} messages={messages}>
      <SidebarProvider defaultOpen={open}><AppSidebar user={user} balance={balance} /></SidebarProvider>
    </NextIntlClientProvider>);
}

it("une entrée « bientôt » n'est pas un lien : aria-disabled, badge « Bientôt », info-bulle au clic", async () => {
  renderSidebar();
  expect(screen.queryByRole("link", { name: /Campagnes/ })).toBeNull();
  const soon = screen.getByRole("button", { name: /Campagnes/ });
  expect(soon.getAttribute("aria-disabled")).toBe("true");
  expect(soon.closest("li")?.textContent).toContain("Bientôt");
  fireEvent.click(soon);
  // barre dépliée aussi : le libellé (parfois tronqué) est rappelé dans l'info-bulle
  expect((await screen.findAllByText("Campagnes · Arrive bientôt")).length).toBeGreaterThan(0);
});

it("l'entrée active porte aria-current=page et data-active, les autres non", () => {
  renderSidebar();
  const clips = screen.getByRole("link", { name: /Mes clips/ });
  expect(clips.getAttribute("aria-current")).toBe("page");
  expect(clips.getAttribute("data-active")).toBe("true");
  expect(screen.getByRole("link", { name: /Tableau de bord/ }).getAttribute("aria-current")).toBeNull();
  nav.pathname = "/app";
  cleanup();
  renderSidebar();
  expect(screen.getByRole("link", { name: /Tableau de bord/ }).getAttribute("aria-current")).toBe("page");
});

it("navigation déclarée : toutes les entrées de NAV_ITEMS, groupes Principal et Compte, libellés anglais", () => {
  renderSidebar({ messages: en, locale: "en" });
  expect(screen.getByRole("navigation", { name: "Back office navigation" })).toBeTruthy();
  expect(screen.getByText("Main")).toBeTruthy();
  expect(screen.getByText("Account")).toBeTruthy();
  for (const name of ["Dashboard", "My clips", "Settings", "Help"]) expect(screen.getByRole("link", { name })).toBeTruthy();
  for (const name of [/Campaigns/, /Twitch/]) expect(screen.getByRole("button", { name })).toBeTruthy();
  expect(screen.getByRole("link", { name: "New video" }).getAttribute("href")).toBe("/app/clips?ajouter=1");
  expect(screen.getByRole("link", { name: "Subscription" }).getAttribute("href")).toBe("/app/subscription");
});

it("marque : lien vers l'accueil du backoffice nommé d'après config/brand.ts, mot-logo et initiale", () => {
  renderSidebar();
  const home = screen.getByRole("link", { name: BRAND.name });
  expect(home.getAttribute("href")).toBe("/app");
  expect(home.querySelector(".font-brand")).toBeTruthy();
});

it("repliée : libellés gardés pour les lecteurs d'écran (liens toujours nommés)", () => {
  renderSidebar({ open: false });
  expect(document.querySelector('[data-slot="sidebar"]')?.getAttribute("data-collapsible")).toBe("icon");
  expect(screen.getByRole("link", { name: /Mes clips/ })).toBeTruthy();
});

it("compte sans nom affiché : @pseudo, initiales du pseudo et e-mail sous le nom", () => {
  renderSidebar({ user: { email: "jean@ex.fr", username: "jean_dupont", display_name: null } });
  const trigger = screen.getByRole("button", { name: /@jean_dupont/ });
  expect(trigger.textContent).toContain("JD");
  expect(trigger.textContent).toContain("jean@ex.fr");
});

it("menu du compte : nom affiché + @pseudo, e-mail tronqué, Paramètres, Aide ; se déconnecter → POST /backend/auth/logout puis accueil", async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", fetchMock);
  renderSidebar({ user: { email: "un.e-mail.tres.long@exemple.fr", username: "elies_h", display_name: "Elies Hariate" } });
  const trigger = screen.getByRole("button", { name: /Elies Hariate/ });
  expect(trigger.textContent).toContain("EH");
  expect(trigger.textContent).toContain("@elies_h");
  expect(trigger.textContent).not.toContain("exemple.fr"); // l'e-mail est dans le menu, pas dans le pied
  fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false });
  expect((await screen.findByRole("menuitem", { name: "Paramètres" })).getAttribute("href")).toBe("/app/settings");
  expect(screen.getByRole("menuitem", { name: "Aide" }).getAttribute("href")).toBe("/app/help");
  const email = screen.getByText("un.e-mail.tres.long@exemple.fr");
  expect(email.className).toContain("truncate");
  expect(email.className).toContain("text-xs");
  expect(email.getAttribute("title")).toBe("un.e-mail.tres.long@exemple.fr");
  expect(screen.getAllByText("@elies_h")).toHaveLength(2);
  fireEvent.click(screen.getByRole("menuitem", { name: "Se déconnecter" }));
  await waitFor(() => expect(go).toHaveBeenCalledWith("/fr"));
  expect(fetchMock).toHaveBeenCalledWith("/backend/auth/logout", expect.objectContaining({ method: "POST" }));
});

it("solde toujours visible : lien vers l'abonnement, « Illimité » pour un compte bêta", () => {
  const pot = (monthly: number, pack: number, quota: number) => ({ monthly, pack, total: monthly + pack, quota });
  renderSidebar({ balance: { unlimited: false, minutes: pot(400, 0, 600), clips: pot(52, 20, 70) } });
  const link = screen.getByRole("link", { name: "Solde 6 h 40 de rediff · 72 clips" });
  expect(link.getAttribute("href")).toBe("/app/subscription");
  cleanup();
  renderSidebar({ balance: { unlimited: true, minutes: pot(0, 0, 0), clips: pot(0, 0, 0) } });
  expect(screen.getByRole("link", { name: "Solde Illimité" })).toBeTruthy();
  cleanup();
  renderSidebar({ balance: null });
  expect(screen.queryByRole("link", { name: /^Solde/ })).toBeNull();
});
