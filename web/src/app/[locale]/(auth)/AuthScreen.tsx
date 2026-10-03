import { redirect } from "next/navigation";
import { getTranslations, setRequestLocale } from "next-intl/server";
import AuthForm, { GOOGLE_ERRORS, type GoogleError } from "@/components/app/AuthForm";
import AuthVisual from "@/components/app/AuthVisual";
import LegalLinks from "@/components/legal/LegalLinks";
import { Card, CardContent } from "@/components/ui/card";
import { BRAND } from "@/config/brand";
import type { Locale } from "@/i18n/routing";
import { safeNext, withLocale } from "@/lib/nav";
import { getProviders, getUser } from "@/lib/session";

export interface AuthPageProps {
  params: Promise<{ locale: string }>;
  searchParams: Promise<{ suite?: string | string[]; erreur?: string | string[] }>;
}

/** Écran commun à la connexion et à l'inscription (blocs shadcn login-04 / signup-04) : carte en deux colonnes dès
 *  768 px (formulaire, visuel de marque), une seule en dessous. Déjà connecté : direction la suite. Pas de sélecteur
 *  de langue : détection automatique, puis langue du compte (voir AuthForm). */
export default async function AuthScreen({ mode, params, searchParams }: AuthPageProps & { mode: "login" | "signup" }) {
  const locale = (await params).locale as Locale; // validée par [locale]/layout.tsx
  setRequestLocale(locale);
  // la page de connexion est dans la langue de son adresse : la suite la suit ; la langue du compte ne s'applique que
  // sans choix explicite (pas de cookie NEXT_LOCALE, voir AuthForm)
  const query = await searchParams;
  const suite = withLocale(safeNext(query.suite, locale), locale);
  // retour de Google en échec (`?erreur=google_denied`…) : message affiché par le formulaire (codes connus seulement)
  const googleError = typeof query.erreur === "string" && (GOOGLE_ERRORS as readonly string[]).includes(query.erreur)
    ? (query.erreur as GoogleError) : null;
  const [user, t, providers] = await Promise.all([getUser(), getTranslations("auth"), getProviders()]);
  // `suite` est déjà une adresse localisée : redirect de next/navigation, pas celui de next-intl (qui la préfixerait)
  if (user) redirect(suite);
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center bg-canvas px-4 py-6 md:p-10">
      <div className="flex w-full max-w-sm flex-col gap-6 md:max-w-4xl">
        <Card className="overflow-hidden p-0">
          <CardContent className="grid p-0 md:grid-cols-2">
            <AuthForm mode={mode} suite={suite} google={providers.google} initialError={googleError} />
            <AuthVisual tagline={t("visualTagline")} caption={t("visualCaption")} />
          </CardContent>
        </Card>
        <p className="px-6 text-center text-xs text-balance text-ink-muted">{t("legal", { product: BRAND.name })}</p>
        <LegalLinks className="flex justify-center" />
      </div>
    </main>
  );
}
