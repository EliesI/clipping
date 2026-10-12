import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";
import en from "../../../../messages/en.json";
import type { CatalogItem } from "@/lib/billing";
import OfferCards from "./OfferCards";

afterEach(cleanup);

const PACKS: CatalogItem[] = [
  { key: "clips_20", clips: 20, minutes: 0, amount_cents: 999, popular: true },
  { key: "hours_5", clips: 0, minutes: 300, amount_cents: 599 },
];
const PLANS: CatalogItem[] = [
  { key: "decouverte", clips: 30, minutes: 240, amount_cents: 1000 },
  { key: "clippeur", clips: 70, minutes: 600, amount_cents: 2900, popular: true },
  { key: "pro", clips: 145, minutes: 1200, amount_cents: 5900 },
];
const view = (props: Partial<React.ComponentProps<typeof OfferCards>> & { kind: "plans" | "packs" }, locale: "fr" | "en" = "fr") => {
  const onPick = vi.fn();
  render(<NextIntlClientProvider locale={locale} messages={locale === "fr" ? fr : en}>
    <OfferCards items={props.kind === "packs" ? PACKS : PLANS} busy={null} onPick={onPick} {...props} />
  </NextIntlClientProvider>);
  return onPick;
};
const card = (name: string) => screen.getByRole("heading", { name }).closest("li") as HTMLElement;

it("packs : nom, prix et prix unitaire (par clip ou par heure) calculés depuis le catalogue", () => {
  view({ kind: "packs" });
  expect(within(card("+20 clips")).getByText("9,99 €")).toBeTruthy();
  expect(within(card("+20 clips")).getByText("0,50 € le clip")).toBeTruthy();
  expect(within(card("+5 h de rediff")).getByText("5,99 €")).toBeTruthy();
  expect(within(card("+5 h de rediff")).getByText("1,20 € l'heure")).toBeTruthy();
});

it("« Le plus populaire » : seulement la carte marquée, bouton plein ; les autres en contour", () => {
  view({ kind: "packs" });
  expect(screen.getAllByText("Le plus populaire")).toHaveLength(1);
  const pop = card("+20 clips");
  expect(within(pop).getByText("Le plus populaire")).toBeTruthy();
  expect(pop.querySelector('[data-popular="true"]')).not.toBeNull();
  expect(within(pop).getByRole("button", { name: "Acheter" }).getAttribute("data-variant")).toBe("primary");
  expect(within(card("+5 h de rediff")).getByRole("button", { name: "Acheter" }).getAttribute("data-variant")).toBe("outline");
});

it("formules : heures de rediff et clips, Clippeur populaire, formule actuelle désactivée, les autres changent par le portail", () => {
  const onPick = view({ kind: "plans", current: "pro" });
  expect(within(card("Découverte")).getByText("4 h de rediff · 30 clips par mois")).toBeTruthy();
  expect(within(card("Découverte")).getByText("10 €")).toBeTruthy();
  expect(within(card("Clippeur")).getByText("10 h de rediff · 70 clips par mois")).toBeTruthy();
  expect(within(card("Clippeur")).getByText("Le plus populaire")).toBeTruthy();
  const current = within(card("Pro")).getByRole("button", { name: "Formule actuelle" }) as HTMLButtonElement;
  expect(current.disabled).toBe(true);
  fireEvent.click(within(card("Clippeur")).getByRole("button", { name: "Changer de formule" }));
  expect(onPick).toHaveBeenCalledWith("clippeur");
});

it("sans abonnement actif : packs « Réservé aux abonnés » (désactivé) avec lien vers les formules", () => {
  const onPick = view({ kind: "packs", locked: true });
  for (const name of ["+20 clips", "+5 h de rediff"]) {
    const btn = within(card(name)).getByRole("button", { name: "Réservé aux abonnés" }) as HTMLButtonElement;
    expect(btn.disabled).toBe(true);
    expect(within(card(name)).getByRole("link", { name: "Voir les formules" }).getAttribute("href")).toBe("#plans");
    expect(within(card(name)).queryByRole("button", { name: "Acheter" })).toBeNull();
  }
  expect(onPick).not.toHaveBeenCalled();
});

it("anglais : libellés traduits", () => {
  view({ kind: "packs", locked: true }, "en");
  expect(within(card("+5 h of VOD")).getByText("€1.20 per hour")).toBeTruthy();
  expect(within(card("+20 clips")).getByText("€0.50 per clip")).toBeTruthy();
  expect(within(card("+20 clips")).getByText("Most popular")).toBeTruthy();
  expect(within(card("+20 clips")).getByRole("button", { name: "Subscribers only" })).toBeTruthy();
});
