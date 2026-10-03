import type { Metadata } from "next";
import { socialMeta } from "@/lib/seo";
import { getTranslations, setRequestLocale } from "next-intl/server";
import AuthCard from "@/components/app/auth/AuthCard";
import ResetPasswordForm from "@/components/app/auth/ResetPasswordForm";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";

type Props = { params: Promise<{ locale: string }>; searchParams: Promise<{ jeton?: string | string[] }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const locale = (await params).locale as Locale;
  const t = await getTranslations({ locale, namespace: "auth.reset" });
  return socialMeta(locale, "/nouveau-mot-de-passe", { title: t("title"), robots: { index: false, follow: false } });
}

export default async function ResetPasswordPage({ params, searchParams }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [t, { jeton }] = await Promise.all([getTranslations("auth.reset"), searchParams]);
  const token = typeof jeton === "string" ? jeton : "";
  return (
    <AuthCard title={t("title")} subtitle={token ? t("subtitle") : undefined}>
      {token ? <ResetPasswordForm token={token} /> : (
        <div className="flex flex-col gap-3">
          <p role="alert" className="rounded-md bg-danger px-3 py-2 text-sm text-danger-ink">{t("missing")}</p>
          <Link href="/mot-de-passe-oublie" className="text-center text-sm font-medium text-accent-ink underline underline-offset-4">{t("requestNew")}</Link>
        </div>
      )}
    </AuthCard>
  );
}
