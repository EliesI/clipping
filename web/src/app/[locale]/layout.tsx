import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale, NextIntlClientProvider } from "next-intl";
import { setRequestLocale } from "next-intl/server";
import { Toaster } from "@/components/ui/sonner";
import { routing } from "@/i18n/routing";
import { inter, spaceGrotesk } from "@/lib/fonts";
import { getLanding } from "@/lib/session";
import { THEME_SCRIPT } from "@/lib/theme";
import "../globals.css";

export async function generateMetadata(): Promise<Metadata> {
  const { product_name } = await getLanding();
  return { title: { template: `%s · ${product_name}`, default: product_name } };
}

export default async function LocaleLayout({ children, params }: {
  children: React.ReactNode; params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  setRequestLocale(locale);
  return (
    <html lang={locale} className={`${inter.variable} ${spaceGrotesk.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body className="bg-canvas font-body text-ink">
        <NextIntlClientProvider>
          {children}
          <Toaster richColors closeButton position="top-right" />
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
