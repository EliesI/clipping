import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { socialMeta } from "@/lib/seo";
import { getTranslations, setRequestLocale } from "next-intl/server";
import AuthCard from "@/components/app/auth/AuthCard";
import TermsForm from "@/components/app/auth/TermsForm";
import { BRAND } from "@/config/brand";
import type { Locale } from "@/i18n/routing";
import { loginUrl, safeNext, termsUrl, withLocale } from "@/lib/nav";
import { getUser } from "@/lib/session";

type Props = { params: Promise<{ locale: string }>; searchParams: Promise<{ suite?: string | string[] }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const locale = (await params).locale as Locale;
  const t = await getTranslations({ locale, namespace: "auth.acceptTerms" });
  return socialMeta(locale, "/accepter-conditions", { title: t("title") });
}

/** Compte créé par Google : CGU/CGV à accepter avant le backoffice (la garde de session y renvoie tant qu'elles ne
 *  le sont pas). Déjà acceptées : direction la suite. */
export default async function AcceptTermsPage({ params, searchParams }: Props) {
  const locale = (await params).locale as Locale;
  setRequestLocale(locale);
  const suite = withLocale(safeNext((await searchParams).suite, locale), locale);
  const [user, t] = await Promise.all([getUser(), getTranslations("auth.acceptTerms")]);
  if (!user) redirect(loginUrl(termsUrl(suite, locale), locale));
  if (user.terms_accepted) redirect(suite);
  return (
    <AuthCard title={t("title")} subtitle={t("subtitle", { product: BRAND.name })}>
      <TermsForm suite={suite} />
    </AuthCard>
  );
}
