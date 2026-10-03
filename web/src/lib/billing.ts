import { apiFetch, BACKEND } from "./api";

export const PLANS = ["decouverte", "clippeur", "pro"] as const;
export const PACKS = ["100", "500", "1500"] as const;
export type Plan = (typeof PLANS)[number];
export type Pack = (typeof PACKS)[number];
export type EntryKind = "grant_monthly" | "expire_monthly" | "grant_pack" | "reserve" | "refund" | "adjust"
  | "usage_unlimited";
export interface Balance { monthly: number; pack: number; total: number; unlimited: boolean }
export interface Entry {
  id: number; delta: number; pool: "monthly" | "pack" | "none"; kind: EntryKind; video_id: number | null;
  video_title: string | null; note: string | null; created_at: string;
}
export interface CatalogItem { key: string; credits: number; amount_cents: number }
/** Contenu de `GET /billing` ; `catalog` est nul quand Stripe est indisponible. */
export interface BillingInfo {
  plan: Plan | null; status: "active" | "past_due" | "canceled" | null; current_period_end: string | null;
  pending_plan: Plan | null; cancel_at_period_end: boolean; unlimited: boolean;
  balance: { monthly: number; pack: number; total: number };
  entries: Entry[]; page: number; has_more: boolean;
  catalog: { plans: CatalogItem[]; packs: CatalogItem[] } | null;
}

/** Erreur de facturation : `code` de l'API (already_subscribed, subscription_required, no_customer,
 *  billing_unavailable, unknown_session) ou « generic » (aussi pour une 422 de validation, `detail` en liste). */
export class BillingError extends Error {
  constructor(public code: string) { super(code); }
}

async function codeOf(r: Response): Promise<string> {
  try {
    const d = (await r.json())?.detail;
    return typeof d?.code === "string" ? d.code : "generic";
  } catch {
    return "generic";
  }
}

async function getJson<T>(path: string): Promise<T> {
  const r = await apiFetch(`${BACKEND}${path}`);
  if (!r.ok) throw new BillingError(await codeOf(r));
  return r.json();
}

async function postUrl(path: string, body: unknown): Promise<string> {
  const r = await apiFetch(`${BACKEND}${path}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!r.ok) throw new BillingError(await codeOf(r));
  return (await r.json()).url as string;
}

export const fetchBilling = (page = 1) => getJson<BillingInfo>(`/billing?page=${page}`);
export const fetchBalance = () => getJson<Balance>("/billing/balance");
export const startCheckout = (choice: { plan: Plan } | { pack: Pack }) => postUrl("/billing/checkout", choice);
export const openPortal = () => postUrl("/billing/portal", {});

export async function checkoutDone(sessionId: string): Promise<boolean> {
  const d = await getJson<{ done: boolean }>(`/billing/checkout-status?session_id=${encodeURIComponent(sessionId)}`);
  return d.done === true;
}

/** 1899 → 18.99 (à formater selon la langue). */
export const euros = (cents: number) => cents / 100;
export const isPlan = (v: unknown): v is Plan => PLANS.includes(v as Plan);
