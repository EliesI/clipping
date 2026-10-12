import { afterEach, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { SidebarProvider } from "@/components/ui/sidebar";
import fr from "../../../messages/fr.json";
import en from "../../../messages/en.json";
import type { Balance, Pot } from "@/lib/billing";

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

const pot = (monthly: number, pack: number, quota: number): Pot => ({ monthly, pack, total: monthly + pack, quota });
/** Clippeur entamé : 6 h 40 sur 10 h de rediff (+5 h de packs), 52 clips sur 70 (+20). */
const CLIPPEUR: Balance = { unlimited: false, minutes: pot(400, 300, 600), clips: pot(52, 20, 70) };

it("bloc : deux lignes (rediff et clips), restants/quota en gras, +packs en accent, barres aria, bouton vers les packs", () => {
  view(CLIPPEUR);
  const hours = screen.getByRole("progressbar", { name: "Heures de rediff restantes ce mois-ci" });
  expect(hours.getAttribute("aria-valuenow")).toBe("400");
  expect(hours.getAttribute("aria-valuemax")).toBe("600");
  expect(hours.getAttribute("aria-valuetext")).toBe("6 h 40 / 10 h de rediff ce mois-ci");
  expect((hours.firstChild as HTMLElement).style.width).toBe("67%");
  const clips = screen.getByRole("progressbar", { name: "Clips restants ce mois-ci" });
  expect(clips.getAttribute("aria-valuenow")).toBe("52");
  expect(clips.getAttribute("aria-valuemin")).toBe("0");
  expect(clips.getAttribute("aria-valuemax")).toBe("70");
  expect(clips.hasAttribute("data-low")).toBe(false);
  expect(screen.getByText("Rediff").className).toContain("uppercase");
  expect(screen.getByText("6 h 40/10 h").className).toContain("font-bold");
  expect(screen.getByText("+5 h").className).toContain("text-accent-ink");
  expect(screen.getByText("52/70").className).toContain("font-bold");
  expect(screen.getByText("+20").className).toContain("text-accent-ink");
  expect(screen.getByRole("link", { name: "+ Acheter un pack" }).getAttribute("href")).toBe("/app/subscription#packs");
  // résumé : totaux disponibles, packs compris
  expect(screen.getByRole("link", { name: "Solde 11 h 40 de rediff · 72 clips" }).getAttribute("href")).toBe("/app/subscription");
});

it("sous 10 % du quota : barre en avertissement ; pas de « +packs » à 0", () => {
  view({ unlimited: false, minutes: pot(500, 0, 600), clips: pot(5, 0, 70) });
  const clips = screen.getByRole("progressbar", { name: "Clips restants ce mois-ci" });
  expect(clips.hasAttribute("data-low")).toBe(true);
  expect(clips.firstElementChild?.className).toContain("bg-warning-ink");
  expect(screen.getByRole("progressbar", { name: /Heures/ }).hasAttribute("data-low")).toBe(false);
  expect(screen.queryByText(/^\+\d/)).toBeNull();
});

it("sans abonnement : totaux des packs, « Choisir une formule » vers les formules, pas de barre", () => {
  view({ unlimited: false, minutes: pot(0, 120, 0), clips: pot(0, 0, 0) });
  expect(screen.getByText("2 h")).toBeTruthy();
  expect(screen.getByText("0")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Choisir une formule" }).getAttribute("href")).toBe("/app/subscription#plans");
  expect(screen.queryByRole("progressbar")).toBeNull();
});

it("compte sans limite : « Illimité » (Unlimited en anglais), sans barre ni bouton", () => {
  const unlimited: Balance = { unlimited: true, minutes: pot(0, 0, 0), clips: pot(0, 0, 0) };
  view(unlimited);
  expect(screen.getByText("Illimité")).toBeTruthy();
  expect(screen.queryByRole("progressbar")).toBeNull();
  expect(screen.getAllByRole("link")).toHaveLength(1);
  cleanup();
  view(unlimited, { locale: "en" });
  expect(screen.getByText("Unlimited")).toBeTruthy();
  expect(screen.getByText("Balance")).toBeTruthy();
});

it("anglais : libellés et bouton « + Buy a pack »", () => {
  view(CLIPPEUR, { locale: "en" });
  expect(screen.getByRole("link", { name: "+ Buy a pack" })).toBeTruthy();
  expect(screen.getByRole("progressbar", { name: "VOD hours left this month" })).toBeTruthy();
});

it("barre repliée : icône, lien nommé, infobulle « 11 h 40 de rediff · 72 clips », ni barre ni bouton", () => {
  view(CLIPPEUR, { open: false });
  expect(screen.getByRole("link", { name: "Solde 11 h 40 de rediff · 72 clips" })).toBeTruthy();
  expect(screen.queryByRole("progressbar")).toBeNull();
  expect(screen.getByText("11 h 40 de rediff · 72 clips")).toBeTruthy();
});
