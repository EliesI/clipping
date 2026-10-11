import { BACKEND, apiFetch } from "./api";
import { BillingError } from "./billing";

export interface AffiliateCommission { id: number; date: string; kind: "sale" | "refund"; base_cents: number;
  amount_cents: number; available_at: string; paid: boolean; }
export interface AffiliatePayout { id: number; date: string; mode: "auto" | "manual"; amount_cents: number;
  reference: string | null; }
/** GET /affiliate (404 : le compte n'est pas affilié). `connect` : compte Stripe qui reçoit les virements. */
export interface AffiliateInfo {
  slug: string; link: string; code: string | null; rate: number; months: number | null; discount_percent: number;
  discount_months: number; status: "active" | "paused"; payout_mode: "auto" | "manual";
  connect: "none" | "pending" | "active" | "unknown"; auto_min_cents: number; hold_days: number;
  stats: { clicks: number; clicks_30d: number; signups: number; paying: number; pending_cents: number;
           due_cents: number; paid_cents: number };
  commissions: AffiliateCommission[]; payouts: AffiliatePayout[];
}

async function postUrl(path: string): Promise<string> {
  const r = await apiFetch(`${BACKEND}${path}`, { method: "POST" });
  if (!r.ok) throw new BillingError(r.status === 503 ? "billing_unavailable" : "generic");
  return (await r.json()).url as string;
}

/** Lien d'inscription Stripe (compte qui reçoit les virements automatiques). */
export const startConnect = () => postUrl("/affiliate/connect");
/** Espace Stripe Express de l'affilié (virements reçus, IBAN) ; compte prêt seulement. */
export const openDashboard = () => postUrl("/affiliate/dashboard");

/** Montant en euros (centimes → « 7,25 € » ou « €7.25 »). */
export function euros(cents: number, locale: string): string {
  return new Intl.NumberFormat(locale === "en" ? "en-GB" : "fr-FR", { style: "currency", currency: "EUR" })
    .format(cents / 100);
}
