import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import LegalDocument from "@/components/legal/LegalDocument";
import type { Locale } from "@/i18n/routing";
import { privacySections } from "@/lib/legal";
import { getLegal } from "@/lib/session";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "legal.privacy" });
  return { title: t("title"), description: t("description") };
}

export default async function PrivacyPage({ params }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [legal, t, tl] = await Promise.all([getLegal(), getTranslations("legal.privacy"), getTranslations("legal")]);
  return <LegalDocument title={t("title")} updated={tl("updated", { date: legal.version })}
    sections={await privacySections(legal)} />;
}
