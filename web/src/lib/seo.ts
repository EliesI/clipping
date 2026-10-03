import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import { BRAND } from "@/config/brand";
import { getPathname } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";

/** Hors prod (CF_ENV ≠ prod, lu à l'exécution par le serveur du site) : pages non indexées. */
export function robotsFor(env: string | undefined): Metadata["robots"] {
  return env === "prod" ? undefined : { index: false, follow: false };
}

/** Adresse publique du site (liens absolus des aperçus) : SITE_URL côté web, localhost en dev. */
export function siteUrl(): URL {
  return new URL(process.env.SITE_URL || "http://localhost:3010");
}

const OG_LOCALE: Record<Locale, string> = { fr: "fr_FR", en: "en_US" };

/** Titre, description et aperçu (Open Graph / Twitter) d'une page publique. `href` : clé de route de routing.ts
 *  (adresse canonique localisée) ; sans `title`, le titre est celui de l'accueil. L'image vient de opengraph-image. */
export async function socialMeta(locale: Locale, href: Parameters<typeof getPathname>[0]["href"],
  opts: { title?: string; description?: string; robots?: Metadata["robots"] } = {}): Promise<Metadata> {
  const t = await getTranslations({ locale, namespace: "seo" });
  const title = opts.title ?? t("title");
  const description = opts.description ?? t("description");
  const url = getPathname({ locale, href });
  return {
    title, description, robots: opts.robots,
    alternates: { canonical: url },
    openGraph: { title: `${title} · ${BRAND.name}`, description, url, siteName: BRAND.name, locale: OG_LOCALE[locale], type: "website" },
    twitter: { card: "summary_large_image", title: `${title} · ${BRAND.name}`, description },
  };
}
