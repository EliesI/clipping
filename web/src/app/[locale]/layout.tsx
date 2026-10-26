import type { Metadata } from "next";
import { cookies } from "next/headers";
import { notFound } from "next/navigation";
import { hasLocale, NextIntlClientProvider } from "next-intl";
import { setRequestLocale } from "next-intl/server";
import ThemeSync from "@/components/app/ThemeSync";
import { Toaster } from "@/components/ui/sonner";
import { BRAND } from "@/config/brand";
import { type Locale, routing } from "@/i18n/routing";
import { FONT_VARIABLES } from "@/lib/fonts";
import { robotsFor, siteUrl, socialMeta } from "@/lib/seo";
import { STATS_FILTER, STATS_ID } from "@/lib/stats";
import { THEME_COOKIE, THEME_SCRIPT } from "@/lib/theme";
import "../globals.css";

/** Défauts de toutes les pages (dont /app : aperçu générique) ; les pages publiques les précisent avec socialMeta. */
export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }): Promise<Metadata> {
  const locale = (await params).locale as Locale;
  const social = hasLocale(routing.locales, locale) ? await socialMeta(locale, "/") : {};
  return {
    ...social, metadataBase: siteUrl(),
    title: { template: `%s · ${BRAND.name}`, default: BRAND.name }, robots: robotsFor(process.env.CF_ENV),
  };
}

export default async function LocaleLayout({ children, params }: {
  children: React.ReactNode; params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  setRequestLocale(locale);
  // thème sombre choisi explicitement : posé dès le rendu serveur, sinon un changement de langue (qui remonte cette
  // mise en page) remplacerait la classe posée par THEME_SCRIPT ; « système » : script + ThemeSync
  const dark = (await cookies()).get(THEME_COOKIE)?.value === "dark";
  return (
    <html lang={locale} className={dark ? `${FONT_VARIABLES} dark` : FONT_VARIABLES} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
        {process.env.CF_ENV === "prod" && (
          <>
            <script dangerouslySetInnerHTML={{ __html: STATS_FILTER }} />
            <script defer src="/stats/script.js" data-website-id={STATS_ID} data-before-send="clipyStats" />
          </>
        )}
      </head>
      <body className="bg-canvas font-body text-ink">
        <ThemeSync />
        <NextIntlClientProvider>
          {children}
          <Toaster richColors closeButton position="top-right" />
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
