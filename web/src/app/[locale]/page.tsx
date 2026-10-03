import type { Metadata } from "next";
import { cookies } from "next/headers";
import { setRequestLocale } from "next-intl/server";
import LandingPage from "@/components/landing/LandingPage";
import type { Locale } from "@/i18n/routing";
import { socialMeta } from "@/lib/seo";
import { getLanding, getUser } from "@/lib/session";
import { THEME_COOKIE, type ThemeChoice } from "@/lib/theme";

type Props = { params: Promise<{ locale: string }> };

const THEMES: ThemeChoice[] = ["light", "dark", "system"];

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  return socialMeta((await params).locale as Locale, "/");
}

/** Accueil public : la langue est détectée automatiquement (pas de sélecteur sur cette page). */
export default async function Home({ params }: Props) {
  const locale = (await params).locale as Locale;
  setRequestLocale(locale);
  const [landing, user, jar] = await Promise.all([getLanding(), getUser().catch(() => null), cookies()]);
  const theme = THEMES.find((x) => x === jar.get(THEME_COOKIE)?.value) ?? "system";
  return <LandingPage landing={landing} signedIn={!!user} theme={theme} />;
}
