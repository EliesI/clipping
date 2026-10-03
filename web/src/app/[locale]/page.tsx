import type { Metadata } from "next";
import { cookies } from "next/headers";
import { getTranslations, setRequestLocale } from "next-intl/server";
import LandingPage from "@/components/landing/LandingPage";
import type { Locale } from "@/i18n/routing";
import { getLanding, getUser } from "@/lib/session";
import { THEME_COOKIE, type ThemeChoice } from "@/lib/theme";

type Props = { params: Promise<{ locale: string }> };

const THEMES: ThemeChoice[] = ["light", "dark", "system"];

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "landing" });
  return { description: t("description") };
}

/** Accueil public : la langue est détectée automatiquement (pas de sélecteur sur cette page). */
export default async function Home({ params }: Props) {
  const locale = (await params).locale as Locale;
  setRequestLocale(locale);
  const [landing, user, jar] = await Promise.all([getLanding(), getUser().catch(() => null), cookies()]);
  const theme = THEMES.find((x) => x === jar.get(THEME_COOKIE)?.value) ?? "system";
  return <LandingPage landing={landing} signedIn={!!user} theme={theme} />;
}
