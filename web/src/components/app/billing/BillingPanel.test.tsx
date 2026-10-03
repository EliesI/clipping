import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";
import type { BillingInfo } from "@/lib/billing";

const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
const go = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof import("@/lib/api")>()), navigation: { go } }));

import BillingPanel from "./BillingPanel";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

const CATALOG = {
  plans: [{ key: "decouverte", credits: 120, amount_cents: 900 }, { key: "clippeur", credits: 600, amount_cents: 2900 },
          { key: "pro", credits: 2000, amount_cents: 7900 }],
  packs: [{ key: "100", credits: 100, amount_cents: 499 }, { key: "500", credits: 500, amount_cents: 1899 },
          { key: "1500", credits: 1500, amount_cents: 5499 }],
};
const BASE: BillingInfo = {
  plan: null, status: null, current_period_end: null, pending_plan: null, cancel_at_period_end: false,
  unlimited: false, balance: { monthly: 0, pack: 40, total: 40 }, page: 1, has_more: false, catalog: CATALOG,
  entries: [{ id: 1, delta: -3, pool: "pack", kind: "reserve", video_id: 7, video_title: "Ma vidéo", note: null,
              created_at: "2026-10-03T10:00:00+00:00" }],
};
const view = (info: Partial<BillingInfo> = {}, initialPlan: "clippeur" | null = null) => render(
  <NextIntlClientProvider locale="fr" messages={fr} timeZone="Europe/Paris">
    <BillingPanel initial={{ ...BASE, ...info }} initialPlan={initialPlan} />
  </NextIntlClientProvider>);

it("sans formule : soldes, historique, « Choisir une formule » puis Checkout", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ url: "https://checkout.stripe.test/cs_1" }))));
  view();
  expect(screen.getByText("Aucune formule")).toBeTruthy();
  expect(screen.getByTestId("balance-pack").textContent).toBe("40");
  expect(screen.getByTestId("balance-total").textContent).toBe("40");
  expect(screen.getByRole("cell", { name: /Vidéo ajoutée/ }).textContent).toContain("Ma vidéo");
  expect(screen.queryByRole("button", { name: "Acheter des crédits" })).toBeNull();      // packs : abonnés seulement
  fireEvent.click(screen.getByRole("button", { name: "Choisir une formule" }));
  const card = screen.getByRole("heading", { name: "Clippeur" }).closest("li") as HTMLElement;
  expect(within(card).getByText("29 €")).toBeTruthy();
  fireEvent.click(within(card).getByRole("button", { name: "S'abonner" }));
  await waitFor(() => expect(go).toHaveBeenCalledWith("https://checkout.stripe.test/cs_1"));
});

it("formule demandée depuis la page des tarifs : formules ouvertes", () => {
  view({}, "clippeur");
  expect(screen.getByRole("heading", { name: "Clippeur" })).toBeTruthy();
});

it("abonné : renouvellement, passage prévu, portail et packs", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ url: "https://billing.stripe.test/p" }))));
  view({ plan: "pro", status: "active", current_period_end: "2026-11-03T10:00:00+00:00", pending_plan: "decouverte" });
  expect(screen.getByText("Pro")).toBeTruthy();
  expect(screen.getByText("Active")).toBeTruthy();
  expect(screen.getByText(/Renouvellement le 3 novembre 2026/)).toBeTruthy();
  expect(screen.getByText(/Passage à Découverte le 3 novembre 2026/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Choisir une formule" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Acheter des crédits" }));
  expect(screen.getByText("500 crédits")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Gérer l'abonnement" }));
  await waitFor(() => expect(go).toHaveBeenCalledWith("https://billing.stripe.test/p"));
});

it("résiliation prévue, paiement en échec, compte sans limite", () => {
  view({ plan: "clippeur", status: "active", current_period_end: "2026-11-03T10:00:00+00:00", cancel_at_period_end: true });
  expect(screen.getByText(/Se termine le 3 novembre 2026/)).toBeTruthy();
  cleanup();
  view({ plan: "clippeur", status: "past_due" });
  expect(screen.getByText(/Le dernier paiement a échoué/)).toBeTruthy();
  cleanup();
  view({ unlimited: true });
  expect(screen.getByText(/Compte sans limite/)).toBeTruthy();
});

it("Stripe indisponible : message à la place des formules ; erreur de Checkout traduite", async () => {
  view({ catalog: null });
  fireEvent.click(screen.getByRole("button", { name: "Choisir une formule" }));
  expect(screen.getByText("Le paiement est indisponible pour le moment. Réessaie plus tard.")).toBeTruthy();
  cleanup();
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: { code: "already_subscribed" } }), { status: 409 })));
  view();
  fireEvent.click(screen.getByRole("button", { name: "Choisir une formule" }));
  fireEvent.click(within(screen.getByRole("heading", { name: "Pro" }).closest("li") as HTMLElement)
    .getByRole("button", { name: "S'abonner" }));
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Tu as déjà une formule : change-la depuis « Gérer l'abonnement »."));
});

it("historique paginé : page suivante chargée depuis l'API", async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ...BASE, page: 2, has_more: false,
    entries: [{ ...BASE.entries[0], id: 2, kind: "adjust", delta: 50, video_id: null, video_title: null, note: "geste" }] })));
  vi.stubGlobal("fetch", fetchMock);
  view({ has_more: true });
  fireEvent.click(screen.getByRole("button", { name: "Suivant" }));
  await waitFor(() => expect(screen.getByRole("cell", { name: /Ajustement/ })).toBeTruthy());
  expect(fetchMock).toHaveBeenCalledWith("/backend/billing?page=2", undefined);
});
