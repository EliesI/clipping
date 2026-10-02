import { cookies, headers } from "next/headers";
import { setRequestLocale } from "next-intl/server";
import AppShell from "@/components/app/AppShell";
import type { Locale } from "@/i18n/routing";
import { SIDEBAR_COOKIE } from "@/lib/navigation";
import { getLanding, requireUser } from "@/lib/session";
import { THEME_COOKIE, type ThemeChoice } from "@/lib/theme";

const THEMES: ThemeChoice[] = ["light", "dark", "system"];

/** Garde d'accès de tout le backoffice : sans session, connexion puis retour à l'adresse demandée (x-pathname, posé
 *  par proxy.ts avec la langue et la query). Les pages n'appellent donc plus requireUser. */
export default async function AppLayout({ children, params }: {
  children: React.ReactNode; params: Promise<{ locale: string }>;
}) {
  const locale = (await params).locale as Locale; // validée par [locale]/layout.tsx
  setRequestLocale(locale);
  const path = (await headers()).get("x-pathname") ?? `/${locale}/app`;
  const user = await requireUser(path, locale);
  const [landing, jar] = await Promise.all([getLanding(), cookies()]);
  const theme = THEMES.find((x) => x === jar.get(THEME_COOKIE)?.value) ?? "system";
  return (
    <AppShell email={user.email} productName={landing.product_name} theme={theme}
      initialCollapsed={jar.get(SIDEBAR_COOKIE)?.value === "collapsed"}>
      {children}
    </AppShell>
  );
}
