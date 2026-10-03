import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";

const billing = vi.hoisted(() => ({ checkoutDone: vi.fn() }));
vi.mock("@/lib/billing", async (orig) => ({ ...(await orig<typeof import("@/lib/billing")>()), checkoutDone: billing.checkoutDone }));
vi.mock("@/i18n/navigation", () => ({ Link: ({ children }: { children: React.ReactNode }) => <a>{children}</a> }));

import CheckoutWait from "./CheckoutWait";

beforeEach(() => vi.useFakeTimers());
afterEach(() => { cleanup(); vi.useRealTimers(); vi.clearAllMocks(); });
const view = (sessionId: string | null) => render(
  <NextIntlClientProvider locale="fr" messages={fr}><CheckoutWait sessionId={sessionId} /></NextIntlClientProvider>);

it("attend le webhook puis confirme", async () => {
  billing.checkoutDone.mockResolvedValueOnce(false).mockResolvedValueOnce(true);
  view("cs_1");
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  expect(screen.getByRole("status").textContent).toContain("Nous attendons la confirmation du paiement");
  await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
  expect(screen.getByRole("status").textContent).toContain("Paiement confirmé");
  expect(billing.checkoutDone).toHaveBeenCalledWith("cs_1");
});

it("au bout de 30 s : délai affiché, l'attente continue", async () => {
  billing.checkoutDone.mockResolvedValue(false);
  view("cs_1");
  await act(async () => { await vi.advanceTimersByTimeAsync(29_000); });
  expect(screen.getByRole("status").textContent).not.toContain("plus de temps");
  await act(async () => { await vi.advanceTimersByTimeAsync(2_000); });
  expect(screen.getByRole("status").textContent).toContain("plus de temps que prévu");
  const calls = billing.checkoutDone.mock.calls.length;
  await act(async () => { await vi.advanceTimersByTimeAsync(2_000); });
  expect(billing.checkoutDone.mock.calls.length).toBe(calls + 1);
});

it("sans session : introuvable, aucun appel", () => {
  view(null);
  expect(screen.getByRole("status").textContent).toContain("Session de paiement introuvable");
  expect(billing.checkoutDone).not.toHaveBeenCalled();
});

it("session pas encore lisible au retour de Stripe : réessaie, puis confirme", async () => {
  const { BillingError } = await import("@/lib/billing");
  billing.checkoutDone.mockRejectedValueOnce(new BillingError("unknown_session")).mockResolvedValueOnce(true);
  view("cs_1");
  await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
  expect(screen.getByRole("status").textContent).toContain("Paiement confirmé");
});

it("session toujours inconnue après 30 s : introuvable", async () => {
  const { BillingError } = await import("@/lib/billing");
  billing.checkoutDone.mockRejectedValue(new BillingError("unknown_session"));
  view("cs_1");
  await act(async () => { await vi.advanceTimersByTimeAsync(32_000); });
  expect(screen.getByRole("status").textContent).toContain("Session de paiement introuvable");
});
