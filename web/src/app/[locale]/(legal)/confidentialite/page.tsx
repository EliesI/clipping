import type { Metadata } from "next";
import { socialMeta } from "@/lib/seo";
import { getTranslations, setRequestLocale } from "next-intl/server";
import LegalDocument from "@/components/legal/LegalDocument";
import type { Locale } from "@/i18n/routing";
import { privacySections } from "@/lib/legal";
import { getLegal } from "@/lib/session";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const locale = (await params).locale as Locale;
  const t = await getTranslations({ locale, namespace: "legal.privacy" });
  // titre exact, sans « · Clipy » : il porte déjà le nom (exigence de TikTok pour la relecture de l'app)
  const meta = await socialMeta(locale, "/confidentialite", { title: t("title"), description: t("description") });
  return { ...meta, title: { absolute: t("title") } };
}

export default async function PrivacyPage({ params }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [legal, t, tl] = await Promise.all([getLegal(), getTranslations("legal.privacy"), getTranslations("legal")]);
  return <LegalDocument title={t("title")} updated={tl("updated", { date: legal.version })}
    sections={await privacySections(legal)} />;
}
