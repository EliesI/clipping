// Côté serveur seulement : lit la session en appelant l'API avec le cookie de la requête.
import { cache } from "react";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { Locale } from "@/i18n/routing";
import { loginUrl } from "./nav";

const API = process.env.API_URL ?? "http://localhost:8000";

/** GET /me. `username` : pseudo (@), `display_name` : nom affiché facultatif. */
export interface User { id: number; email: string; locale: Locale; username: string; display_name: string | null; }
/** Le nom du produit ne vient plus de l'API (`product_name` est ignoré) : voir config/brand.ts. */
export interface Landing {
  plans: { name: string; price_eur: number; credits: number }[];
  demo: { id: number; title: string; duration: number }[];
}
export class ServiceUnavailable extends Error {}

const DEFAULT_LANDING: Landing = {
  demo: [],
  plans: [{ name: "Découverte", price_eur: 9, credits: 120 }, { name: "Clippeur", price_eur: 29, credits: 600 },
          { name: "Pro", price_eur: 79, credits: 2000 }],
};

export async function apiGet<T>(path: string): Promise<{ status: number; data: T | null }> {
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

/** Mémorisé pour le rendu en cours : la garde du backoffice et la page lisent la session une seule fois. */
export const getUser = cache(async (): Promise<User | null> => {
  const { status, data } = await apiGet<User>("/me");
  return status === 200 ? data : null;
});

/** `path` : adresse complète de la page (langue et query comprises), où revenir après la connexion. */
export async function requireUser(path: string, locale: Locale): Promise<User> {
  const user = await getUser();
  if (!user) redirect(loginUrl(path, locale));
  return user;
}

/** Contenu de la page d'accueil ; valeurs par défaut si l'API ne répond pas (la vitrine reste affichée). */
export async function getLanding(): Promise<Landing> {
  try {
    const { data } = await apiGet<Landing>("/landing");
    return data ?? DEFAULT_LANDING;
  } catch {
    return DEFAULT_LANDING;
  }
}
