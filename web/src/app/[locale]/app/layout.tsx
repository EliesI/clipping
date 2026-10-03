import { cookies, headers } from "next/headers";
import { setRequestLocale } from "next-intl/server";
import AppShell from "@/components/app/AppShell";
import type { Locale } from "@/i18n/routing";
import { SIDEBAR_COOKIE } from "@/lib/navigation";
import { guardPath } from "@/lib/nav";
import { getBalance, requireUser } from "@/lib/session";
import { THEME_COOKIE, type ThemeChoice } from "@/lib/theme";

const THEMES: ThemeChoice[] = ["light", "dark", "system"];

/** Garde d'accès du backoffice au premier chargement : sans session, connexion puis retour à l'adresse demandée
 *  (x-pathname, posé par proxy.ts avec la langue et la query, filtré par guardPath). En navigation client, Next ne
 *  réexécute pas cette mise en page : chaque page lit donc l'API par apiGet ou sessionUser (redirection sur 401). */
export default async function AppLayout({ children, params }: {
  children: React.ReactNode; params: Promise<{ locale: string }>;
}) {
  const locale = (await params).locale as Locale; // validée par [locale]/layout.tsx
  setRequestLocale(locale);
  const path = guardPath((await headers()).get("x-pathname"), locale);
  const user = await requireUser(path, locale);
  const balance = await getBalance();
  const jar = await cookies();
  const theme = THEMES.find((x) => x === jar.get(THEME_COOKIE)?.value) ?? "system";
  return (
    // barre dépliée par défaut ; repliée seulement si le cookie de shadcn vaut « false »
    <AppShell user={user} balance={balance} unverifiedEmail={user.email_verified ? null : user.email} theme={theme} defaultOpen={jar.get(SIDEBAR_COOKIE)?.value !== "false"}>
      {children}
    </AppShell>
  );
}
