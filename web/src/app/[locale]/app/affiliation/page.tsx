import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { getTranslations, setRequestLocale } from "next-intl/server";
import AffiliatePanel from "@/components/app/affiliate/AffiliatePanel";
import PageHeader from "@/components/app/PageHeader";
import type { Locale } from "@/i18n/routing";
import type { AffiliateInfo } from "@/lib/affiliate";
import { apiGet } from "@/lib/session";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "affiliate" });
  return { title: t("title") };
}

// réservée aux affiliés : 404 pour les autres comptes (l'API répond 404 « not_affiliate »)
export default async function Affiliation({ params }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [{ data }, t] = await Promise.all([apiGet<AffiliateInfo>("/affiliate"), getTranslations("affiliate")]);
  if (!data) notFound();
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("subtitle")} />
      <AffiliatePanel info={data} />
    </div>
  );
}
