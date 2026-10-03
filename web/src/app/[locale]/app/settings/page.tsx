import type { Metadata } from "next";
import { cookies } from "next/headers";
import { getTranslations, setRequestLocale } from "next-intl/server";
import BillingPanel from "@/components/app/billing/BillingPanel";
import DeleteAccountForm from "@/components/app/settings/DeleteAccountForm";
import NotificationsForm from "@/components/app/settings/NotificationsForm";
import AppearanceForm from "@/components/app/settings/AppearanceForm";
import PageHeader from "@/components/app/PageHeader";
import ProfileForm from "@/components/app/settings/ProfileForm";
import PasswordForm from "@/components/app/settings/PasswordForm";
import SettingsTabs from "@/components/app/settings/SettingsTabs";
import type { Locale } from "@/i18n/routing";
import { type BillingInfo, isPlan } from "@/lib/billing";
import { parseTab } from "@/lib/settings";
import { apiGet, sessionUser } from "@/lib/session";
import { THEME_COOKIE, type ThemeChoice } from "@/lib/theme";

type Props = { params: Promise<{ locale: string }>; searchParams: Promise<{ onglet?: string | string[]; formule?: string | string[] }> };
const THEMES: ThemeChoice[] = ["light", "dark", "system"];

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "settings" });
  return { title: t("title") };
}

// session vérifiée à chaque navigation par apiGet / sessionUser (la garde de app/layout.tsx ne tourne qu'au chargement)
export default async function Settings({ params, searchParams }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [user, jar, t, { onglet, formule }] = await Promise.all([sessionUser(), cookies(), getTranslations("settings"), searchParams]);
  const theme = THEMES.find((x) => x === jar.get(THEME_COOKIE)?.value) ?? "system";
  const tab = parseTab(onglet);
  // facturation lue seulement quand son onglet est ouvert (le catalogue Stripe n'est pas demandé pour rien)
  const billing = tab === "billing" ? (await apiGet<BillingInfo>("/billing")).data : null;
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("subtitle")} />
      <SettingsTabs tab={tab} panels={{
        profile: <ProfileForm email={user.email} username={user.username} displayName={user.display_name} />,
        security: <PasswordForm />,
        notifications: <NotificationsForm initial={user.notify_clips_ready} />,
        appearance: <AppearanceForm initial={theme} />,
        billing: billing ? <BillingPanel initial={billing} initialPlan={isPlan(formule) ? formule : null} /> : null,
        account: <DeleteAccountForm />,
      }} />
    </div>
  );
}
