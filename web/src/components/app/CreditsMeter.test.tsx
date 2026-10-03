import { afterEach, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { SidebarProvider } from "@/components/ui/sidebar";
import fr from "../../../messages/fr.json";
import en from "../../../messages/en.json";
import type { Balance } from "@/lib/billing";

vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children, ...rest }: { href: string | { pathname: string; hash?: string }; children: React.ReactNode }) =>
    <a href={typeof href === "string" ? href : `${href.pathname}${href.hash ? `#${href.hash}` : ""}`} {...rest}>{children}</a>,
}));

import CreditsMeter from "./CreditsMeter";

afterEach(cleanup);

function view(balance: Balance, { locale = "fr" as "fr" | "en", open = true } = {}) {
  return render(
    <NextIntlClientProvider locale={locale} messages={locale === "fr" ? fr : en}>
      <SidebarProvider defaultOpen={open}><CreditsMeter balance={balance} /></SidebarProvider>
    </NextIntlClientProvider>);
}

it("bloc : CRÉDITS, restants/quota en gras, +packs en accent, barre aria, bouton vers les packs", () => {
  view({ monthly: 432, pack: 500, total: 932, unlimited: false, quota: 600 });
  const bar = screen.getByRole("progressbar", { name: "Crédits du mois restants" });
  expect(bar.getAttribute("aria-valuenow")).toBe("432");
  expect(bar.getAttribute("aria-valuemin")).toBe("0");
  expect(bar.getAttribute("aria-valuemax")).toBe("600");
  expect(bar.hasAttribute("data-low")).toBe(false);
  expect((bar.firstChild as HTMLElement).style.width).toBe("72%");
  expect(screen.getByText("Crédits").className).toContain("uppercase");
  expect(screen.getByText("432/600").className).toContain("font-bold");
  expect(screen.getByText("+500").className).toContain("text-accent-ink");
  const buy = screen.getByRole("link", { name: "+ Acheter des crédits" });
  expect(buy.getAttribute("href")).toBe("/app/subscription#packs");
  expect(screen.getByRole("link", { name: "Crédits 432/600 +500" }).getAttribute("href")).toBe("/app/subscription");
});

it("sous 10 % du quota : barre en avertissement ; pas de « +packs » à 0", () => {
  view({ monthly: 50, pack: 0, total: 50, unlimited: false, quota: 600 });
  const bar = screen.getByRole("progressbar");
  expect(bar.hasAttribute("data-low")).toBe(true);
  expect(bar.firstElementChild?.className).toContain("bg-warning-ink");
  expect(screen.queryByText(/^\+\d/)).toBeNull();
});

it("sans abonnement : « 0 », « Choisir une formule » vers les formules, pas de barre", () => {
  view({ monthly: 0, pack: 0, total: 0, unlimited: false, quota: 0 });
  expect(screen.getByText("0")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Choisir une formule" }).getAttribute("href")).toBe("/app/subscription#plans");
  expect(screen.queryByRole("progressbar")).toBeNull();
});

it("compte sans limite : « Illimité » (Unlimited en anglais), sans barre ni bouton", () => {
  view({ monthly: 0, pack: 0, total: 0, unlimited: true });
  expect(screen.getByText("Illimité")).toBeTruthy();
  expect(screen.queryByRole("progressbar")).toBeNull();
  expect(screen.getAllByRole("link")).toHaveLength(1);
  cleanup();
  view({ monthly: 0, pack: 0, total: 0, unlimited: true }, { locale: "en" });
  expect(screen.getByText("Unlimited")).toBeTruthy();
  expect(screen.getByText("Credits")).toBeTruthy();
});

it("anglais : bouton « + Buy credits »", () => {
  view({ monthly: 10, pack: 0, total: 10, unlimited: false, quota: 120 }, { locale: "en" });
  expect(screen.getByRole("link", { name: "+ Buy credits" })).toBeTruthy();
});

it("barre repliée : icône, lien nommé, infobulle « 432/600 +500 », ni barre ni bouton", () => {
  view({ monthly: 432, pack: 500, total: 932, unlimited: false, quota: 600 }, { open: false });
  expect(screen.getByRole("link", { name: "Crédits 432/600 +500" })).toBeTruthy();
  expect(screen.queryByRole("progressbar")).toBeNull();
  expect(screen.getByText("432/600 +500")).toBeTruthy();
});
