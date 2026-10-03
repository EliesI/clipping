import type { Locale } from "@/i18n/routing";

const LOCALES = ["fr", "en"];

/** Chemin de retour après connexion : chemin interne uniquement (voir les cas piégés dans nav.test.ts). On refuse
 *  « // », tout antislash, espace ou caractère de contrôle (les navigateurs suppriment tabulations et sauts de ligne :
 *  « /\t/evil.com » deviendrait « //evil.com »), puis on vérifie que l'URL résolue reste sur la même origine. */
export function safeNext(s: string | string[] | null | undefined, locale: Locale): string {
  const fallback = `/${locale}/app`;
  if (typeof s !== "string" || !s.startsWith("/") || s.startsWith("//") || /[\x00-\x20\x7f\\]/.test(s)) return fallback;
  try {
    const u = new URL(s, "http://x");
    if (u.origin !== "http://x") return fallback;
  } catch {
    return fallback;
  }
  const first = s.split("/")[1]?.split("?")[0] ?? "";
  return LOCALES.includes(first) ? s : `/${locale}${s}`;
}

/** Même chemin interne dans une autre langue (les pages du backoffice ont la même adresse dans les deux langues). */
export function withLocale(path: string, locale: Locale): string {
  const safe = safeNext(path, locale);
  const m = safe.match(/^\/(fr|en)(?=[/?#]|$)(.*)$/);
  return m ? `/${locale}${m[2]}` : safe;
}

export function loginUrl(path: string, locale: Locale): string {
  return `/${locale}/${locale === "en" ? "login" : "connexion"}?suite=${encodeURIComponent(path)}`;
}

/** Écran « Accepter les CGU/CGV » (compte créé par Google), puis retour à `path`. */
export function termsUrl(path: string, locale: Locale): string {
  return `/${locale}/${locale === "en" ? "accept-terms" : "accepter-conditions"}?suite=${encodeURIComponent(path)}`;
}

/** Chemin de retour lu par la garde du backoffice dans `x-pathname`. Le proxy pose cet en-tête, mais les adresses
 *  qu'il ne traite pas (avec un point) laissent passer celui du client : on n'accepte qu'un chemin du backoffice de
 *  la langue de la page, nettoyé par safeNext, sinon l'accueil du backoffice. */
export function guardPath(raw: string | null | undefined, locale: Locale): string {
  const fallback = `/${locale}/app`;
  if (!raw || !new RegExp(`^/${locale}/app(?=[/?#]|$)`).test(raw)) return fallback;
  return safeNext(raw, locale);
}
