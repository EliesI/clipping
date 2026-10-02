import { redirect } from "next/navigation";
import { getTranslations, setRequestLocale } from "next-intl/server";
import AuthForm from "@/components/app/AuthForm";
import LocaleSwitcher from "@/components/app/LocaleSwitcher";
import Logo from "@/components/app/Logo";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { safeNext, withLocale } from "@/lib/nav";
import { getLanding, getUser } from "@/lib/session";

export interface AuthPageProps {
  params: Promise<{ locale: string }>;
  searchParams: Promise<{ suite?: string | string[] }>;
}

/** Écran commun à la connexion et à l'inscription (déjà connecté : direction la suite). */
export default async function AuthScreen({ mode, params, searchParams }: AuthPageProps & { mode: "login" | "signup" }) {
  const locale = (await params).locale as Locale; // validée par [locale]/layout.tsx
  setRequestLocale(locale);
  // la page de connexion est dans la langue choisie (bascule FR/EN comprise) : la suite la suit ; la langue du compte
  // ne s'applique que sans choix explicite (pas de cookie NEXT_LOCALE, voir AuthForm)
  const suite = withLocale(safeNext((await searchParams).suite, locale), locale);
  const [user, landing, t, tc] = await Promise.all([
    getUser(), getLanding(), getTranslations("auth"), getTranslations("common"),
  ]);
  // `suite` est déjà une adresse localisée : redirect de next/navigation, pas celui de next-intl (qui la préfixerait)
  if (user) redirect(suite);
  const signup = mode === "signup";
  return (
    <main className="flex min-h-dvh flex-col items-center px-4 py-6">
      <div className="flex w-full max-w-md items-center justify-between">
        <Link href="/" aria-label={tc("home")} className="rounded-md outline-none focus-visible:ring-2 focus-visible:ring-focus">
          <Logo name={landing.product_name} />
        </Link>
        <LocaleSwitcher label={tc("language")} signedIn={false} />
      </div>
      <div className="flex w-full flex-1 items-center justify-center py-10">
        <Card className="w-full max-w-md">
          <CardHeader>
            <CardTitle className="font-heading text-2xl">
              <h1>{signup ? t("signupTitle") : t("loginTitle")}</h1>
            </CardTitle>
            <CardDescription>{signup ? t("signupSubtitle") : t("loginSubtitle")}</CardDescription>
          </CardHeader>
          <CardContent>
            <AuthForm mode={mode} suite={suite} />
          </CardContent>
        </Card>
      </div>
    </main>
  );
}
