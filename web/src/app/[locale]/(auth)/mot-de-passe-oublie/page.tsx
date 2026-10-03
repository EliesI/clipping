import type { Metadata } from "next";
import { socialMeta } from "@/lib/seo";
import { getTranslations, setRequestLocale } from "next-intl/server";
import AuthCard from "@/components/app/auth/AuthCard";
import ForgotPasswordForm from "@/components/app/auth/ForgotPasswordForm";
import type { Locale } from "@/i18n/routing";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const locale = (await params).locale as Locale;
  const t = await getTranslations({ locale, namespace: "auth.forgot" });
  return socialMeta(locale, "/mot-de-passe-oublie", { title: t("title") });
}

export default async function ForgotPasswordPage({ params }: Props) {
  setRequestLocale((await params).locale as Locale);
  const t = await getTranslations("auth.forgot");
  return (
    <AuthCard title={t("title")} subtitle={t("subtitle")}>
      <ForgotPasswordForm />
    </AuthCard>
  );
}
