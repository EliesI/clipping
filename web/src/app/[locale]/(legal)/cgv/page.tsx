import type { Metadata } from "next";
import { socialMeta } from "@/lib/seo";
import { getTranslations, setRequestLocale } from "next-intl/server";
import LegalDocument from "@/components/legal/LegalDocument";
import type { Locale } from "@/i18n/routing";
import { termsSections } from "@/lib/legal";
import { getLegal } from "@/lib/session";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const locale = (await params).locale as Locale;
  const t = await getTranslations({ locale, namespace: "legal.terms" });
  // titre exact, sans « · Clipy » : il porte déjà le nom (exigence de TikTok pour la relecture de l'app)
  const meta = await socialMeta(locale, "/cgv", { title: t("title"), description: t("description") });
  return { ...meta, title: { absolute: t("title") } };
}

export default async function TermsPage({ params }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [legal, t, tl] = await Promise.all([getLegal(), getTranslations("legal.terms"), getTranslations("legal")]);
  return <LegalDocument title={t("title")} updated={tl("updated", { date: legal.version })}
    sections={await termsSections(legal)} />;
}
