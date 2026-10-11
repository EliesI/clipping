import createMiddleware from "next-intl/middleware";
import { NextResponse, type NextFetchEvent, type NextRequest } from "next/server";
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

/** Langue détectée pour une adresse sans langue : cookie NEXT_LOCALE, sinon la première langue prise en charge
 *  d'Accept-Language par ordre de préférence (q compris, comme la négociation de next-intl pour « / »), sinon fr. */
export function preferredLocale(req: NextRequest): Locale {
  const cookie = req.cookies.get("NEXT_LOCALE")?.value;
  if (cookie === "fr" || cookie === "en") return cookie;
  const ranked = (req.headers.get("accept-language") ?? "")
    .split(",")
    .map((part, i) => {
      const [tag, ...params] = part.trim().split(";");
      const q = params.map((x) => x.trim().match(/^q=([\d.]+)$/)?.[1]).find(Boolean);
      return { lang: tag.trim().toLowerCase().split("-")[0], q: q === undefined ? 1 : Number(q), i };
    })
    .filter((x) => x.q > 0)
    .sort((a, b) => b.q - a.q || a.i - b.i);
  const found = ranked.find((x) => x.lang === "fr" || x.lang === "en");
  return (found?.lang as Locale | undefined) ?? "fr";
}

/** Lien d'affiliation (`?ref=<slug>`) : cookie de 60 jours lu à l'inscription par l'API (dernier lien cliqué). */
export const REF_COOKIE = "clipy_ref";
const REF_MAX_AGE = 60 * 24 * 3600;
const API = process.env.API_URL ?? "http://localhost:8000";

/** Slug d'affiliation valide de l'adresse, sinon null. */
export function refOf(search: URLSearchParams): string | null {
  const ref = search.get("ref")?.trim().toLowerCase() ?? "";
  return /^[a-z0-9][a-z0-9_-]{1,38}[a-z0-9]$/.test(ref) ? ref : null;
}

/** Même adresse sans `ref` (le clic n'est compté qu'une fois, l'adresse partagée reste propre). */
export function withoutRef(url: URL): URL {
  const clean = new URL(url);
  clean.searchParams.delete("ref");
  return clean;
}

export default function proxy(req: NextRequest, event?: NextFetchEvent) {
  const ref = refOf(req.nextUrl.searchParams);
  if (req.nextUrl.searchParams.has("ref")) {
    const res = NextResponse.redirect(withoutRef(req.nextUrl), 307);
    if (ref) {
      res.cookies.set({ name: REF_COOKIE, value: ref, path: "/", maxAge: REF_MAX_AGE, sameSite: "lax", httpOnly: true,
                        secure: process.env.CF_ENV === "prod" });
      // clic compté par l'API, sans retarder la redirection ; l'adresse du visiteur sert seulement au plafond anti-abus
      const ip = req.headers.get("x-forwarded-for") ?? "";
      event?.waitUntil(fetch(`${API}/affiliate/click`, {
        method: "POST", headers: { "Content-Type": "application/json", ...(ip ? { "X-Forwarded-For": ip } : {}) },
        body: JSON.stringify({ slug: ref }),
      }).catch(() => undefined));
    }
    return res;
  }
  const { pathname, search } = req.nextUrl;
  const legacy = legacyRedirect(pathname, search, preferredLocale(req));
  if (legacy) return NextResponse.redirect(new URL(legacy, req.url), 307);
  // chemin demandé (langue et query comprises), lu par les gardes serveur pour revenir ici après la connexion ;
  // le middleware de next-intl recopie les en-têtes de la requête dans sa réponse. L'en-tête éventuel du client est
  // retiré d'abord (la garde le filtre aussi : guardPath, pour les adresses que ce proxy ne traite pas)
  req.headers.delete("x-pathname");
  req.headers.set("x-pathname", pathname + search);
  return intl(req);
}

export const config = { matcher: ["/((?!backend|_next|.*\\..*).*)"] };
