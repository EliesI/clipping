import { afterEach, expect, it, vi } from "vitest";
import { BillingError, checkoutDone, euros, hoursLabel, isPlan, openPortal, startCheckout, unitPrice } from "./billing";

afterEach(() => vi.unstubAllGlobals());
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

it("Checkout : POST avec la formule, renvoie l'adresse Stripe", async () => {
  const fetchMock = vi.fn().mockResolvedValue(json(200, { url: "https://checkout.stripe.test/cs_1" }));
  vi.stubGlobal("fetch", fetchMock);
  expect(await startCheckout({ plan: "clippeur" })).toBe("https://checkout.stripe.test/cs_1");
  expect(fetchMock).toHaveBeenCalledWith("/backend/billing/checkout", expect.objectContaining({
    method: "POST", body: JSON.stringify({ plan: "clippeur" }) }));
});

it.each([[409, "already_subscribed"], [403, "subscription_required"], [503, "billing_unavailable"]])(
  "%s → BillingError(%s)", async (status, code) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(status, { detail: { code } })));
    await expect(startCheckout({ pack: "clips_20" })).rejects.toEqual(new BillingError(code));
  });

it("erreur sans code : generic ; portail et état d'un Checkout", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("oups", { status: 500 })));
  await expect(openPortal()).rejects.toMatchObject({ code: "generic" });
  const fetchMock = vi.fn().mockResolvedValue(json(200, { done: true }));
  vi.stubGlobal("fetch", fetchMock);
  expect(await checkoutDone("cs_1/x")).toBe(true);
  expect(fetchMock.mock.calls[0][0]).toBe("/backend/billing/checkout-status?session_id=cs_1%2Fx");
});

it("erreur 422 de validation (detail en liste) : generic", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json(422, { detail: [{ loc: ["body", "plan"], msg: "x" }] })));
  await expect(startCheckout({ plan: "pro" })).rejects.toMatchObject({ code: "generic" });
});

it("euros et isPlan", () => {
  expect(euros(1899)).toBe(18.99);
  expect(isPlan("pro")).toBe(true);
  expect(isPlan("gratuit")).toBe(false);
});

it("heures de rediff : « 2 h 05 », « 10 h », « 45 min », négatif", () => {
  expect(hoursLabel(125)).toBe("2 h 05");
  expect(hoursLabel(600)).toBe("10 h");
  expect(hoursLabel(45)).toBe("45 min");
  expect(hoursLabel(0)).toBe("0 min");
  expect(hoursLabel(-90)).toBe("−1 h 30");
});

it("prix unitaire d'un pack : par clip ou par heure", () => {
  expect(unitPrice({ key: "clips_20", clips: 20, minutes: 0, amount_cents: 999 })).toEqual({ per: "clip", cents: 49.95 });
  expect(unitPrice({ key: "hours_5", clips: 0, minutes: 300, amount_cents: 599 })).toEqual({ per: "hour", cents: 119.8 });
  expect(unitPrice({ key: "vide", clips: 0, minutes: 0, amount_cents: 100 })).toBeNull();
});
