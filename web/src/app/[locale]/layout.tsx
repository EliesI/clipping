import type { Metadata } from "next";
import { cookies } from "next/headers";
import { notFound } from "next/navigation";
import { hasLocale, NextIntlClientProvider } from "next-intl";
import { setRequestLocale } from "next-intl/server";
import ThemeSync from "@/components/app/ThemeSync";
import { Toaster } from "@/components/ui/sonner";
import { BRAND } from "@/config/brand";
import { routing } from "@/i18n/routing";
import { FONT_VARIABLES } from "@/lib/fonts";
import { robotsFor } from "@/lib/seo";
import { THEME_COOKIE, THEME_SCRIPT } from "@/lib/theme";
import "../globals.css";

export async function generateMetadata(): Promise<Metadata> {
  return { title: { template: `%s · ${BRAND.name}`, default: BRAND.name }, robots: robotsFor(process.env.CF_ENV) };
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
