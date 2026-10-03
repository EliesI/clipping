import type { Metadata } from "next";
import { socialMeta } from "@/lib/seo";
import { getTranslations, setRequestLocale } from "next-intl/server";
import AuthCard from "@/components/app/auth/AuthCard";
import ConfirmEmail from "@/components/app/auth/ConfirmEmail";
import type { Locale } from "@/i18n/routing";

type Props = { params: Promise<{ locale: string }>; searchParams: Promise<{ jeton?: string | string[] }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const locale = (await params).locale as Locale;
  const t = await getTranslations({ locale, namespace: "auth.confirm" });
  return socialMeta(locale, "/confirmer-email", { title: t("title"), robots: { index: false, follow: false } });
}

export default async function ConfirmEmailPage({ params, searchParams }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [t, { jeton }] = await Promise.all([getTranslations("auth.confirm"), searchParams]);
  const token = typeof jeton === "string" ? jeton : "";
  return (
    <AuthCard title={t("title")}>
      {token ? <ConfirmEmail token={token} /> : (
        <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{t("missing")}</p>
      )}
    </AuthCard>
  );
}
