import type { Metadata } from "next";
import { socialMeta } from "@/lib/seo";
import { getTranslations, setRequestLocale } from "next-intl/server";
import LegalDocument from "@/components/legal/LegalDocument";
import type { Locale } from "@/i18n/routing";
import { mentionsSections } from "@/lib/legal";
import { getLegal } from "@/lib/session";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const locale = (await params).locale as Locale;
  const t = await getTranslations({ locale, namespace: "legal.mentions" });
  return socialMeta(locale, "/mentions-legales", { title: t("title"), description: t("description") });
}

export default async function LegalNoticePage({ params }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [legal, t, tl] = await Promise.all([getLegal(), getTranslations("legal.mentions"), getTranslations("legal")]);
  return <LegalDocument title={t("title")} updated={tl("updated", { date: legal.version })}
    sections={await mentionsSections(legal)} />;
}
