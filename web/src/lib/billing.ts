import { apiFetch, BACKEND } from "./api";

export const PLANS = ["decouverte", "clippeur", "pro"] as const;
export const PACKS = ["100", "500", "1500"] as const;
export type Plan = (typeof PLANS)[number];
export type Pack = (typeof PACKS)[number];
export type EntryKind = "grant_monthly" | "expire_monthly" | "grant_pack" | "reserve" | "refund" | "adjust"
  | "usage_unlimited";
/** `quota` : crédits accordés pour le mois en cours (0 sans abonnement actif), dénominateur de la barre de crédits. */
export interface Balance {
  monthly: number; pack: number; total: number; unlimited: boolean; quota?: number;
  preanalysis_left_s?: number | null;   // recherche des moments restante ce mois-ci (null : illimité)
}
export interface Entry {
  id: number; delta: number; pool: "monthly" | "pack" | "none"; kind: EntryKind; video_id: number | null;
  video_title: string | null; note: string | null; created_at: string;
}
/** `popular` : carte « Le plus populaire » (défini dans config/landing.yaml). */
export interface CatalogItem { key: string; credits: number; amount_cents: number; popular?: boolean }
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

/** Prix d'un crédit en centimes (499 € / 100 crédits → 4,99). */
export const centsPerCredit = (item: CatalogItem) => item.amount_cents / item.credits;
/** Pack de référence pour les économies : le moins cher par lot, c'est-à-dire le plus petit. */
export const basePack = (packs: CatalogItem[]): CatalogItem | undefined =>
  packs.reduce<CatalogItem | undefined>((a, p) => (a === undefined || p.credits < a.credits ? p : a), undefined);
/** Économie en % du prix par crédit par rapport au pack de référence (0 pour lui-même ou s'il n'y en a pas). */
export const savingPercent = (item: CatalogItem, base: CatalogItem | undefined) =>
  base && base !== item ? Math.max(0, Math.round((1 - centsPerCredit(item) / centsPerCredit(base)) * 100)) : 0;
