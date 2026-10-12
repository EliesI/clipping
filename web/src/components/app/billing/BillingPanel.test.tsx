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
  plans: [{ key: "decouverte", clips: 30, minutes: 240, amount_cents: 1000 },
          { key: "clippeur", clips: 70, minutes: 600, amount_cents: 2900, popular: true },
          { key: "pro", clips: 145, minutes: 1200, amount_cents: 5900 }],
  packs: [{ key: "clips_20", clips: 20, minutes: 0, amount_cents: 999, popular: true },
          { key: "hours_5", clips: 0, minutes: 300, amount_cents: 599 }],
};
const BASE: BillingInfo = {
  plan: null, status: null, current_period_end: null, pending_plan: null, cancel_at_period_end: false,
  unlimited: false, page: 1, has_more: false, catalog: CATALOG,
  balance: { unlimited: false, clips: { monthly: 0, pack: 40, total: 40, quota: 0 },
             minutes: { monthly: 0, pack: 125, total: 125, quota: 0 } },
  entries: [{ id: 1, delta: -125, unit: "minutes", pool: "pack", kind: "reserve", video_id: 7, video_title: "Ma vidéo",
              note: null, created_at: "2026-10-03T10:00:00+00:00" },
            { id: 2, delta: -1, unit: "clips", pool: "pack", kind: "reserve", video_id: 7, video_title: "Ma vidéo",
              note: null, created_at: "2026-10-03T10:00:00+00:00" }],
};
const view = (info: Partial<BillingInfo> = {}) => render(
  <NextIntlClientProvider locale="fr" messages={fr} timeZone="Europe/Paris">
    <BillingPanel initial={{ ...BASE, ...info }} />
  </NextIntlClientProvider>);
const card = (name: string) => screen.getByRole("heading", { name }).closest("li") as HTMLElement;

it("sans formule : deux soldes, packs réservés aux abonnés, formules et Checkout, historique en bas", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ url: "https://checkout.stripe.test/cs_1" }))));
  view();
  expect(screen.getByText("Aucune formule")).toBeTruthy();
  expect(screen.getByTestId("balance-minutes").textContent).toBe("2 h 05");
  expect(screen.getByTestId("balance-clips").textContent).toBe("40");
  expect(screen.getByText("0 min du mois · 2 h 05 en packs")).toBeTruthy();
  expect(screen.getByText("0 du mois · 40 en packs")).toBeTruthy();
  // historique : quantité avec son unité, libellé selon l'unité
  expect(screen.getByRole("cell", { name: /Analyse d'une rediff/ }).textContent).toContain("Ma vidéo");
  expect(screen.getByRole("cell", { name: "−2 h 05 d'analyse" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: /Création de clips/ })).toBeTruthy();
  expect(screen.getByRole("cell", { name: "−1 clip" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Gérer l'abonnement" })).toBeNull();      // pas de client Stripe
  expect(screen.getAllByRole("button", { name: "Réservé aux abonnés" })).toHaveLength(2);
  expect(screen.queryByRole("button", { name: "Acheter" })).toBeNull();
  // ordre : packs, formules, historique
  const order = ["Acheter un pack", "Formules", "Historique"].map((n) => screen.getByRole("heading", { name: n }));
  order.slice(1).forEach((h, i) => expect(order[i].compareDocumentPosition(h) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy());
  fireEvent.click(within(card("Clippeur")).getByRole("button", { name: "S'abonner" }));
  await waitFor(() => expect(go).toHaveBeenCalledWith("https://checkout.stripe.test/cs_1"));
});

it("abonné : renouvellement, passage prévu, portail et packs", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ url: "https://billing.stripe.test/p" }))));
  view({ plan: "pro", status: "active", current_period_end: "2026-11-03T10:00:00+00:00", pending_plan: "decouverte" });
  expect(within(card("Pro")).getByRole("button", { name: "Formule actuelle" })).toBeTruthy();
  expect(screen.getByText("Active")).toBeTruthy();
  expect(screen.getByText(/Renouvellement le 3 novembre 2026/)).toBeTruthy();
  expect(screen.getByText(/Passage à Découverte le 3 novembre 2026/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Réservé aux abonnés" })).toBeNull();
  expect(within(card("+20 clips")).getByRole("button", { name: "Acheter" })).toBeTruthy();
  expect(within(card("+5 h de rediff")).getByRole("button", { name: "Acheter" })).toBeTruthy();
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
  expect(screen.getByText("Le paiement est indisponible pour le moment. Réessaie plus tard.")).toBeTruthy();
  cleanup();
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: { code: "already_subscribed" } }), { status: 409 })));
  view();
  fireEvent.click(within(card("Pro")).getByRole("button", { name: "S'abonner" }));
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Tu as déjà une formule : change-la depuis « Gérer l'abonnement »."));
});

it("historique paginé : page suivante chargée depuis l'API", async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ...BASE, page: 2, has_more: false,
    entries: [{ ...BASE.entries[1], id: 3, kind: "adjust", delta: 5, video_id: null, video_title: null, note: "geste" }] })));
  vi.stubGlobal("fetch", fetchMock);
  view({ has_more: true });
  fireEvent.click(screen.getByRole("button", { name: "Suivant" }));
  await waitFor(() => expect(screen.getByRole("cell", { name: /Ajustement/ })).toBeTruthy());
  expect(screen.getByRole("cell", { name: "+5 clips" })).toBeTruthy();
  expect(fetchMock).toHaveBeenCalledWith("/backend/billing?page=2", undefined);
});
