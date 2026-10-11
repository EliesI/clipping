import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";
import type { AffiliateInfo } from "@/lib/affiliate";

const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
const go = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof import("@/lib/api")>()), navigation: { go } }));

import AffiliatePanel from "./AffiliatePanel";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

const BASE: AffiliateInfo = {
  slug: "toto", link: "https://www.clipy.fr/?ref=toto", code: "TOTO", rate: 25, months: 12, discount_percent: 20,
  discount_months: 1, status: "active", payout_mode: "auto", connect: "none", auto_min_cents: 5000, hold_days: 30,
  stats: { clicks: 12, clicks_30d: 5, signups: 3, paying: 1, pending_cents: 725, due_cents: 1450, paid_cents: 0 },
  commissions: [{ id: 1, date: "2026-10-01T10:00:00+00:00", kind: "sale", base_cents: 2900, amount_cents: 725,
                  available_at: "2099-10-31T10:00:00+00:00", paid: false }],
  payouts: [],
};
const view = (info: Partial<AffiliateInfo> = {}) => render(
  <NextIntlClientProvider locale="fr" messages={fr} timeZone="Europe/Paris">
    <AffiliatePanel info={{ ...BASE, ...info }} />
  </NextIntlClientProvider>);

it("lien, code, chiffres et commission en garantie", () => {
  view();
  expect(screen.getByTestId("aff-link").textContent).toBe("https://www.clipy.fr/?ref=toto");
  expect(screen.getByTestId("aff-code").textContent).toBe("TOTO");
  expect(screen.getByText("25 % de chaque paiement · pendant 12 mois par client · payable 30 jours après le paiement")).toBeTruthy();
  expect(screen.getByTestId("aff-due").textContent).toMatch(/14,50\s€/);
  expect(screen.getByText(/En garantie jusqu'au/)).toBeTruthy();
});

it("sans compte Stripe : le bouton ouvre l'inscription Stripe", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ url: "https://connect.stripe.test/acct_1" }))));
  view();
  fireEvent.click(screen.getByRole("button", { name: "Activer le virement automatique" }));
  await waitFor(() => expect(go).toHaveBeenCalledWith("https://connect.stripe.test/acct_1"));
});

it("Stripe indisponible : message d'erreur", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 503 })));
  view();
  fireEvent.click(screen.getByRole("button", { name: "Activer le virement automatique" }));
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Stripe ne répond pas pour le moment. Réessaie dans quelques minutes."));
});

it("compte prêt ou versement manuel : pas de bouton", () => {
  view({ connect: "active" });
  expect(screen.getByText("Virement automatique actif")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /Activer|Reprendre/ })).toBeNull();
  expect(screen.getByRole("button", { name: "Mon espace Stripe" })).toBeTruthy();
  cleanup();
  view({ payout_mode: "manual", commissions: [], payouts: [{ id: 1, date: "2026-10-05T10:00:00+00:00", mode: "manual", amount_cents: 1450, reference: null }] });
  expect(screen.getByText("Tes commissions te sont versées par virement par l'équipe Clipy.")).toBeTruthy();
  expect(screen.getByText("Pas encore de commission : partage ton lien pour commencer.")).toBeTruthy();
  expect(screen.getByText("Virement")).toBeTruthy();
});
