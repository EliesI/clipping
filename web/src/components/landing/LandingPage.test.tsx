import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";
import en from "../../../messages/en.json";
import type { Landing } from "@/lib/session";

vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) =>
    <a href={String(href)} {...rest}>{children}</a>,
}));

import LandingPage from "./LandingPage";

afterEach(cleanup);

const PLANS: Landing["plans"] = [
  { name: "Découverte", price_eur: 9, credits: 120 }, { name: "Clippeur", price_eur: 29, credits: 600 },
  { name: "Pro", price_eur: 79, credits: 2000 },
];
const DEMO: Landing["demo"] = [
  { id: 1, title: "Le pari", duration: 30 }, { id: 2, title: "La chute", duration: 40 },
  { id: 3, title: "Le final", duration: 25 }, { id: 4, title: "En trop", duration: 20 },
];

function view({ signedIn = false, demo = DEMO, plans = PLANS, locale = "fr" as "fr" | "en" } = {}) {
  return render(
    <NextIntlClientProvider locale={locale} messages={locale === "fr" ? fr : en}>
      <LandingPage landing={{ demo, plans }} signedIn={signedIn} theme="system" />
    </NextIntlClientProvider>);
}

it("en-tête : mot-logo Clipy, Connexion et Créer un compte ; aucun sélecteur de langue", () => {
  view();
  const header = screen.getByRole("banner");
  expect(within(header).getByRole("link", { name: "Clipy" }).getAttribute("href")).toBe("/");
  expect(within(header).getByRole("link", { name: "Connexion" }).getAttribute("href")).toBe("/connexion");
  expect(within(header).getByRole("link", { name: "Créer un compte" }).getAttribute("href")).toBe("/inscription");
  expect(screen.queryByRole("button", { name: "Langue" })).toBeNull();
  expect(screen.queryByRole("combobox")).toBeNull();
});

it("héros : titre, nom du produit via BRAND, deux boutons", () => {
  view();
  expect(screen.getByRole("heading", { level: 1 }).textContent).toContain("clips verticaux");
  expect(screen.getByText(/Clipy repère les meilleurs moments/)).toBeTruthy();
  const main = screen.getByRole("main");
  expect(within(main).getAllByRole("link", { name: "Créer un compte" })[0].getAttribute("href")).toBe("/inscription");
  expect(within(main).getByRole("link", { name: "Voir comment ça marche" }).getAttribute("href")).toBe("#how");
  expect(document.getElementById("how")).not.toBeNull();
});

it("aperçu : trois clips de démo au plus, dans une rangée qui défile volontairement", () => {
  view();
  const preview = screen.getByRole("figure", { name: "Aperçu : exemples de clips générés" });
  expect(preview.querySelectorAll("video")).toHaveLength(3);
  expect(within(preview).queryByLabelText("En trop")).toBeNull();
  expect(preview.querySelector("[data-scroll-x]")?.className).toContain("overflow-x-auto");
});

it("aperçu sans clips (API muette) : trois emplacements neutres", () => {
  view({ demo: [] });
  expect(screen.getAllByRole("img", { name: "Exemple de clip" })).toHaveLength(3);
  expect(document.querySelector("video")).toBeNull();
});

it("étapes et fonctionnalités", () => {
  view();
  const how = document.getElementById("how") as HTMLElement;
  expect(within(how).getAllByRole("listitem")).toHaveLength(3);
  const features = document.getElementById("features") as HTMLElement;
  expect(within(features).getAllByRole("heading", { level: 3 })).toHaveLength(6);
  expect(within(features).getByText("Bientôt")).toBeTruthy();
});

it("tarifs : trois cartes, celle du milieu mise en avant, prix et crédits", () => {
  view();
  const pricing = document.getElementById("pricing") as HTMLElement;
  const cards = pricing.querySelectorAll('[data-slot="card"]');
  expect(cards).toHaveLength(3);
  expect([...cards].map((c) => c.hasAttribute("data-featured"))).toEqual([false, true, false]);
  expect(within(cards[1] as HTMLElement).getByText("Le plus choisi")).toBeTruthy();
  expect(within(cards[1] as HTMLElement).getByText("29 €")).toBeTruthy();
  expect(within(cards[1] as HTMLElement).getByText("600 crédits par mois")).toBeTruthy();
  expect(within(pricing).getAllByRole("link", { name: "Commencer" })).toHaveLength(3);
});

it("FAQ : accordéon, une réponse à la fois", () => {
  view();
  const faq = document.getElementById("faq") as HTMLElement;
  const q1 = within(faq).getByRole("button", { name: "Qu'est-ce qu'un crédit ?" });
  const q2 = within(faq).getByRole("button", { name: "Les tarifs sont-ils définitifs ?" });
  expect(q1.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(q1);
  expect(q1.getAttribute("aria-expanded")).toBe("true");
  fireEvent.click(q2);
  expect(q1.getAttribute("aria-expanded")).toBe("false");
  expect(within(faq).getByText(/Clipy est en bêta/)).toBeTruthy();
});

it("connecté : accès aux clips à la place de la connexion", () => {
  view({ signedIn: true });
  const header = screen.getByRole("banner");
  expect(within(header).getByRole("link", { name: "Mes clips" }).getAttribute("href")).toBe("/app");
  expect(screen.queryByRole("link", { name: "Connexion" })).toBeNull();
  expect(screen.queryByRole("link", { name: "Créer un compte" })).toBeNull();
  expect(screen.getAllByRole("link", { name: /Ouvrir mes clips/ }).length).toBeGreaterThan(0);
});

it("pied de page en colonnes, avec mention de l'année", () => {
  view();
  const footer = screen.getByRole("contentinfo");
  expect(within(footer).getByRole("link", { name: "Tarifs" }).getAttribute("href")).toBe("#pricing");
  expect(within(footer).getByText(`© ${new Date().getFullYear()} Clipy`)).toBeTruthy();
});

it("anglais : textes traduits et prix au format anglais", () => {
  view({ locale: "en" });
  expect(within(screen.getByRole("banner")).getByRole("link", { name: "Log in" })).toBeTruthy();
  expect(screen.getByText("€29")).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Frequently asked questions" })).toBeTruthy();
});

it("composants de l'accueil : aucune couleur en dur, aucun overflow-x masqué", () => {
  const dir = path.dirname(new URL(import.meta.url).pathname);
  for (const f of readdirSync(dir).filter((x) => x.endsWith(".tsx") && !x.endsWith(".test.tsx"))) {
    const src = readFileSync(path.join(dir, f), "utf8");
    expect(src, f).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgb\(|hsl\(/);
    expect(src, f).not.toMatch(/overflow-x-hidden|overflow-x:\s*hidden/);
  }
});
