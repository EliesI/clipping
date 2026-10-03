import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";
import en from "../../../../messages/en.json";
import type { CatalogItem } from "@/lib/billing";
import OfferCards from "./OfferCards";

afterEach(cleanup);

const PACKS: CatalogItem[] = [
  { key: "100", credits: 100, amount_cents: 499 }, { key: "500", credits: 500, amount_cents: 1899, popular: true },
  { key: "1500", credits: 1500, amount_cents: 5499 },
];
const PLANS: CatalogItem[] = [
  { key: "decouverte", credits: 120, amount_cents: 900 }, { key: "clippeur", credits: 600, amount_cents: 2900, popular: true },
  { key: "pro", credits: 2000, amount_cents: 7900 },
];
const view = (props: Partial<React.ComponentProps<typeof OfferCards>> & { kind: "plans" | "packs" }, locale: "fr" | "en" = "fr") => {
  const onPick = vi.fn();
  render(<NextIntlClientProvider locale={locale} messages={locale === "fr" ? fr : en}>
    <OfferCards items={props.kind === "packs" ? PACKS : PLANS} busy={null} onPick={onPick} {...props} />
  </NextIntlClientProvider>);
  return onPick;
};
const card = (name: string) => screen.getByRole("heading", { name }).closest("li") as HTMLElement;

it("packs : prix par crédit et économie calculés depuis le catalogue (pas de badge sur le pack de référence)", () => {
  view({ kind: "packs" });
  expect(within(card("100 crédits")).getByText("5,0 ct/crédit")).toBeTruthy();
  expect(within(card("100 crédits")).queryByText(/−/)).toBeNull();
  expect(within(card("500 crédits")).getByText("3,8 ct/crédit")).toBeTruthy();
  expect(within(card("500 crédits")).getByText("−24 %")).toBeTruthy();
  expect(within(card("1500 crédits")).getByText("3,7 ct/crédit")).toBeTruthy();
  expect(within(card("1500 crédits")).getByText("−27 %")).toBeTruthy();
});

it("« Le plus populaire » : seulement la carte marquée, bouton plein ; les autres en contour", () => {
  view({ kind: "packs" });
  expect(screen.getAllByText("Le plus populaire")).toHaveLength(1);
  const pop = card("500 crédits");
  expect(within(pop).getByText("Le plus populaire")).toBeTruthy();
  expect(pop.querySelector('[data-popular="true"]')).not.toBeNull();
  expect(within(pop).getByRole("button", { name: "Acheter" }).getAttribute("data-variant")).toBe("primary");
  expect(within(card("100 crédits")).getByRole("button", { name: "Acheter" }).getAttribute("data-variant")).toBe("outline");
});

it("formules : Clippeur populaire, formule actuelle marquée et désactivée, les autres changent par le portail", () => {
  const onPick = view({ kind: "plans", current: "pro" });
  expect(within(card("Clippeur")).getByText("Le plus populaire")).toBeTruthy();
  const current = within(card("Pro")).getByRole("button", { name: "Formule actuelle" }) as HTMLButtonElement;
  expect(current.disabled).toBe(true);
  fireEvent.click(within(card("Clippeur")).getByRole("button", { name: "Changer de formule" }));
  expect(onPick).toHaveBeenCalledWith("clippeur");
});

it("sans abonnement actif : packs « Réservé aux abonnés » (désactivé) avec lien vers les formules", () => {
  const onPick = view({ kind: "packs", locked: true });
  for (const name of ["100 crédits", "500 crédits", "1500 crédits"]) {
    const btn = within(card(name)).getByRole("button", { name: "Réservé aux abonnés" }) as HTMLButtonElement;
    expect(btn.disabled).toBe(true);
    expect(within(card(name)).getByRole("link", { name: "Voir les formules" }).getAttribute("href")).toBe("#plans");
    expect(within(card(name)).queryByRole("button", { name: "Acheter" })).toBeNull();
  }
  expect(onPick).not.toHaveBeenCalled();
});

it("anglais : libellés traduits", () => {
  view({ kind: "packs", locked: true }, "en");
  expect(within(card("500 credits")).getByText("3.8 ct/credit")).toBeTruthy();
  expect(within(card("500 credits")).getByText("Most popular")).toBeTruthy();
  expect(within(card("500 credits")).getByRole("button", { name: "Subscribers only" })).toBeTruthy();
});
