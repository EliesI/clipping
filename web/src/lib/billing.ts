import { apiFetch, BACKEND } from "./api";

export const PLANS = ["decouverte", "clippeur", "pro"] as const;
export const PACKS = ["clips_20", "hours_5"] as const;
export type Plan = (typeof PLANS)[number];
export type Pack = (typeof PACKS)[number];
/** Unité d'un solde : clips créés, ou minutes de rediff analysées (recherche des moments). */
export type Unit = "clips" | "minutes";
export type EntryKind = "grant_monthly" | "expire_monthly" | "grant_pack" | "reserve" | "refund" | "adjust"
  | "usage_unlimited";
/** Solde d'une unité : réserve du mois (remise à zéro au renouvellement) et des packs (jamais remise à zéro) ;
 *  `quota` : octroi du mois en cours (0 sans abonnement actif), dénominateur de la barre. */
export interface Pot { monthly: number; pack: number; total: number; quota: number }
/** Contenu de `GET /billing/balance` : clips et minutes d'analyse. */
export interface Balance { unlimited: boolean; clips: Pot; minutes: Pot }
export interface Entry {
  id: number; delta: number; unit: Unit; pool: "monthly" | "pack" | "none"; kind: EntryKind; video_id: number | null;
  video_title: string | null; note: string | null; created_at: string;
}
/** Formule ou pack du catalogue Stripe (clips et minutes d'analyse accordés). `popular` : carte « Le plus
 *  populaire » (défini dans config/landing.yaml). */
export interface CatalogItem { key: string; clips: number; minutes: number; amount_cents: number; popular?: boolean }
/** Contenu de `GET /billing` ; `catalog` est nul quand Stripe est indisponible. */
export interface BillingInfo {
  plan: Plan | null; status: "active" | "past_due" | "canceled" | null; current_period_end: string | null;
  pending_plan: Plan | null; cancel_at_period_end: boolean; unlimited: boolean;
  balance: Balance;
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

/** Minutes d'analyse → « 2 h 05 », « 10 h », « 45 min » (négatif : « −1 h 30 »). */
export function hoursLabel(minutes: number): string {
  const sign = minutes < 0 ? "−" : "";
  const m = Math.abs(Math.round(minutes)), h = Math.floor(m / 60);
  return sign + (h ? `${h} h${m % 60 ? ` ${String(m % 60).padStart(2, "0")}` : ""}` : `${m} min`);
}

/** Prix unitaire d'un pack en centimes : par clip (pack de clips) ou par heure de rediff (pack d'heures). */
export function unitPrice(item: CatalogItem): { per: "clip" | "hour"; cents: number } | null {
  if (item.clips > 0) return { per: "clip", cents: item.amount_cents / item.clips };
  if (item.minutes > 0) return { per: "hour", cents: item.amount_cents / (item.minutes / 60) };
  return null;
}
