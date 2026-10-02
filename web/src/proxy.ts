import createMiddleware from "next-intl/middleware";
import { NextResponse, type NextRequest } from "next/server";
import { routing, type Locale } from "./i18n/routing";

const intl = createMiddleware(routing);
const LEGACY: [RegExp, (m: RegExpMatchArray, l: Locale) => string][] = [
  [/^\/connexion\/?$/, (_m, l) => (l === "en" ? "/en/login" : "/fr/connexion")],
  [/^\/inscription\/?$/, (_m, l) => (l === "en" ? "/en/signup" : "/fr/inscription")],
  [/^\/app(\/.*)?$/, (m, l) => `/${l}/app${m[1] ?? ""}`],
  [/^\/clips\/(\d+)\/edit\/?$/, (m, l) => `/${l}/app/clips/${m[1]}/edit`],
];

/** Anciennes adresses sans langue → leur équivalent localisé (307), query conservée. */
export function legacyRedirect(pathname: string, search: string, locale: Locale): string | null {
  for (const [re, to] of LEGACY) {
    const m = pathname.match(re);
    if (m) return to(m, locale) + search;
  }
  return null;
}

// TRANSITION (tâches 5 à 7) : les pages pas encore migrées sous [locale] restent servies par leur ancienne route
// (groupe app/(legacy)). Retirer chaque ligne quand la page correspondante existe sous [locale], puis la fonction.
const TRANSITION: [RegExp, (m: RegExpMatchArray) => string][] = [
  [/^\/(?:fr|en)\/app\/clips\/(\d+)\/edit\/?$/, (m) => `/clips/${m[1]}/edit`], // éditeur (tâche 7)
  [/^\/(?:fr|en)\/app(\/.*)?$/, (m) => `/app${m[1] ?? ""}`], // backoffice (tâche 5)
  [/^\/(?:fr|en)\/?$/, () => "/"], // accueil (tâche 6)
];

export function transitionRewrite(pathname: string): string | null {
  for (const [re, to] of TRANSITION) {
    const m = pathname.match(re);
    if (m) return to(m);
  }
  return null;
}

function preferredLocale(req: NextRequest): Locale {
  const cookie = req.cookies.get("NEXT_LOCALE")?.value;
  if (cookie === "fr" || cookie === "en") return cookie;
  const accept = req.headers.get("accept-language") ?? "";
  return /^\s*en\b/i.test(accept) ? "en" : "fr";
}

export default function proxy(req: NextRequest) {
  const { pathname, search } = req.nextUrl;
  const legacy = legacyRedirect(pathname, search, preferredLocale(req));
  if (legacy) return NextResponse.redirect(new URL(legacy, req.url), 307);
  // chemin demandé (langue et query comprises), lu par les gardes serveur pour revenir ici après la connexion ;
  // le middleware de next-intl recopie les en-têtes de la requête dans sa réponse
  req.headers.set("x-pathname", pathname + search);
  const old = transitionRewrite(pathname);
  if (old) return NextResponse.rewrite(new URL(old + search, req.url), { request: { headers: req.headers } });
  return intl(req);
}

export const config = { matcher: ["/((?!backend|_next|.*\\..*).*)"] };
