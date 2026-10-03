import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import BillingPanel from "@/components/app/billing/BillingPanel";
import PageHeader from "@/components/app/PageHeader";
import type { Locale } from "@/i18n/routing";
import type { BillingInfo } from "@/lib/billing";
import { apiGet } from "@/lib/session";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "billing" });
  return { title: t("title") };
}

// session vérifiée à chaque navigation par apiGet (la garde de app/layout.tsx ne tourne qu'au chargement)
export default async function Subscription({ params }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [{ data }, t] = await Promise.all([apiGet<BillingInfo>("/billing"), getTranslations("billing")]);
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("subtitle")} />
      {data && <BillingPanel initial={data} />}
    </div>
  );
}
