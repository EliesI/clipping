// Côté serveur seulement : lit la session en appelant l'API avec le cookie de la requête.
import { cache } from "react";
import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import { getLocale } from "next-intl/server";
import type { Locale } from "@/i18n/routing";
import type { Balance } from "./billing";
import { guardPath, loginUrl, termsUrl } from "./nav";

const API = process.env.API_URL ?? "http://localhost:8000";

/** GET /me. `username` : pseudo (@), `display_name` : nom affiché facultatif. */
export interface User { id: number; email: string; locale: Locale; username: string; display_name: string | null;
  email_verified: boolean; notify_clips_ready: boolean;
  /** faux : compte créé par Google, sans mot de passe */ has_password: boolean;
  /** faux : CGU/CGV pas encore acceptées (compte créé par Google) → écran des CGU avant le backoffice */
  terms_accepted: boolean;
  /** vrai : le compte est affilié (entrée « Affiliation » du menu) */ affiliate: boolean; }
/** Contenu de `GET /landing` (le nom du produit vient de config/brand.ts, pas de l'API). */
export interface Landing {
  plans: { key?: "decouverte" | "clippeur" | "pro"; name: string; price_eur: number; credits: number; popular?: boolean;
    preanalysis_h?: number }[];
  demo: { id: number; title: string; duration: number }[];
}
/** Contenu de `GET /legal` (config/legal.yaml). */
export interface LegalHost { id: "hostinger" | "cloudflare" | "runpod"; nom: string; adresse: string | null; site: string; }
export interface Legal {
  version: string;
  editeur: { denomination: string; forme: string; siren: string; siret: string; adresse: string;
             email_contact: string; telephone: string; directeur_publication: string; tva: string; };
  hebergeurs: LegalHost[];
  mediateur: { nom: string | null; site: string | null };
}
export class ServiceUnavailable extends Error {}

const DEFAULT_LANDING: Landing = {
  demo: [],
  plans: [{ key: "decouverte", name: "Découverte", price_eur: 9, credits: 120 },
          { key: "clippeur", name: "Clippeur", price_eur: 29, credits: 600, popular: true },
          { key: "pro", name: "Pro", price_eur: 79, credits: 2000 }],
};

async function fetchApi<T>(path: string): Promise<{ status: number; data: T | null }> {
  const cookie = (await cookies()).toString();
  let r: Response;
  try {
    r = await fetch(`${API}${path}`, { headers: { cookie }, cache: "no-store" });
  } catch {
    throw new ServiceUnavailable("API injoignable");
  }
  if (r.status >= 500) throw new ServiceUnavailable(`API en erreur (${r.status})`);
  return { status: r.status, data: r.ok ? ((await r.json()) as T) : null };
}

/** Chemin de la page demandée (x-pathname posé par proxy.ts), filtré par guardPath, pour y revenir après connexion. */
export async function currentPath(locale: Locale): Promise<string> {
  return guardPath((await headers()).get("x-pathname"), locale);
}

/** Lecture de l'API pour les pages du backoffice. Sur 401 (session expirée ou supprimée), connexion puis retour ici :
 *  en navigation client, Next ne réexécute pas la mise en page commune, donc pas sa garde d'accès. */
export async function apiGet<T>(path: string): Promise<{ status: number; data: T | null }> {
  const res = await fetchApi<T>(path);
  if (res.status === 401) {
    const locale = (await getLocale()) as Locale;
    redirect(loginUrl(await currentPath(locale), locale));
  }
  return res;
}

/** Mémorisé pour le rendu en cours : la garde du backoffice et la page lisent la session une seule fois. Sans
 *  redirection (pages publiques : null si personne n'est connecté). */
export const getUser = cache(async (): Promise<User | null> => {
  const { status, data } = await fetchApi<User>("/me");
  return status === 200 ? data : null;
});

/** Pages du backoffice : utilisateur connecté, sinon connexion puis retour à la page (voir apiGet). Mémorisé. */
export const sessionUser = cache(async (): Promise<User> => {
  const user = await getUser();
  const locale = (await getLocale()) as Locale;
  if (!user) redirect(loginUrl(await currentPath(locale), locale));
  if (!user.terms_accepted) redirect(termsUrl(await currentPath(locale), locale));
  return user;
});

/** `path` : adresse complète de la page (langue et query comprises), où revenir après la connexion. */
export async function requireUser(path: string, locale: Locale): Promise<User> {
  const user = await getUser();
  if (!user) redirect(loginUrl(path, locale));
  if (!user.terms_accepted) redirect(termsUrl(path, locale));
  return user;
}

/** Solde de crédits du compte connecté (barre latérale) ; null si l'API ne répond pas : le site reste utilisable. */
export async function getBalance(): Promise<Balance | null> {
  try {
    const { status, data } = await fetchApi<Balance>("/billing/balance");
    return status === 200 ? data : null;
  } catch {
    return null;
  }
}

/** Moyens de connexion en plus de l'e-mail (bouton Google) ; aucun si l'API ne répond pas. */
export async function getProviders(): Promise<{ google: boolean }> {
  try {
    const { data } = await fetchApi<{ google: boolean }>("/auth/providers");
    return { google: data?.google === true };
  } catch {
    return { google: false };
  }
}

/** Contenu de la page d'accueil ; valeurs par défaut si l'API ne répond pas (la vitrine reste affichée). */
export async function getLanding(): Promise<Landing> {
  try {
    const { data } = await fetchApi<Landing>("/landing");
    return data ?? DEFAULT_LANDING;
  } catch {
    return DEFAULT_LANDING;
  }
}

/** Identité de l'éditeur pour les pages légales ; ServiceUnavailable si l'API ne répond pas (page d'erreur). */
export async function getLegal(): Promise<Legal> {
  const { data } = await fetchApi<Legal>("/legal");
  if (!data) throw new ServiceUnavailable("GET /legal sans contenu");
  return data;
}
