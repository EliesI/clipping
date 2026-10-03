import type { Metadata } from "next";
import { cookies } from "next/headers";
import { getTranslations, setRequestLocale } from "next-intl/server";
import DeleteAccountForm from "@/components/app/settings/DeleteAccountForm";
import NotificationsForm from "@/components/app/settings/NotificationsForm";
import AppearanceForm from "@/components/app/settings/AppearanceForm";
import PageHeader from "@/components/app/PageHeader";
import ProfileForm from "@/components/app/settings/ProfileForm";
import PasswordForm from "@/components/app/settings/PasswordForm";
import SettingsTabs from "@/components/app/settings/SettingsTabs";
import { redirect } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { parseTab } from "@/lib/settings";
import { sessionUser } from "@/lib/session";
import { THEME_COOKIE, type ThemeChoice } from "@/lib/theme";

type Props = { params: Promise<{ locale: string }>; searchParams: Promise<{ onglet?: string | string[] }> };
const THEMES: ThemeChoice[] = ["light", "dark", "system"];

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "settings" });
  return { title: t("title") };
}

// session vérifiée à chaque navigation par apiGet / sessionUser (la garde de app/layout.tsx ne tourne qu'au chargement)
export default async function Settings({ params, searchParams }: Props) {
  const locale = (await params).locale as Locale;
  setRequestLocale(locale);
  const [user, jar, t, { onglet }] = await Promise.all([sessionUser(), cookies(), getTranslations("settings"), searchParams]);
  const theme = THEMES.find((x) => x === jar.get(THEME_COOKIE)?.value) ?? "system";
  // ancienne adresse de la facturation (liens d'e-mails, favoris) : la page Abonnement
  if (onglet === "billing") redirect({ href: "/app/subscription", locale });
  const tab = parseTab(onglet);
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("subtitle")} />
      <SettingsTabs tab={tab} panels={{
        profile: <ProfileForm email={user.email} username={user.username} displayName={user.display_name} />,
        security: <PasswordForm hasPassword={user.has_password} />,
        notifications: <NotificationsForm initial={user.notify_clips_ready} />,
        appearance: <AppearanceForm initial={theme} />,
        account: <DeleteAccountForm hasPassword={user.has_password} />,
      }} />
    </div>
  );
}
