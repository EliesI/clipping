import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import CheckoutWait from "@/components/app/billing/CheckoutWait";
import PageHeader from "@/components/app/PageHeader";
import type { Locale } from "@/i18n/routing";
import { sessionUser } from "@/lib/session";

type Props = { params: Promise<{ locale: string }>; searchParams: Promise<{ session_id?: string | string[] }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "billing.success" });
  return { title: t("title") };
}

// retour de Stripe Checkout : session vérifiée (sessionUser), solde (heures de rediff et clips) confirmé par le webhook (CheckoutWait)
export default async function CheckoutSuccess({ params, searchParams }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [, t, { session_id }] = await Promise.all([sessionUser(), getTranslations("billing.success"), searchParams]);
  return (
    <div className="mx-auto flex w-full max-w-xl flex-col gap-6">
      <PageHeader title={t("title")} />
      <CheckoutWait sessionId={typeof session_id === "string" && session_id ? session_id : null} />
    </div>
  );
}
