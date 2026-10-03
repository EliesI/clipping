import { getTranslations, setRequestLocale } from "next-intl/server";
import Logo from "@/components/app/Logo";
import { BRAND } from "@/config/brand";
import LegalLinks from "@/components/legal/LegalLinks";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";

/** Pages légales : en-tête (logo vers l'accueil), texte en colonne lisible, liens légaux en pied de page. */
export default async function LegalLayout({ children, params }: {
  children: React.ReactNode; params: Promise<{ locale: string }>;
}) {
  setRequestLocale((await params).locale as Locale);
  const tc = await getTranslations("common");
  return (
    <div className="flex min-h-dvh flex-col bg-canvas">
      <header className="border-b border-border">
        <div className="mx-auto flex w-full max-w-3xl items-center px-4 py-4 md:px-6">
          <Link href="/" aria-label={`${BRAND.name} - ${tc("home")}`}
            className="rounded-md outline-none focus-visible:ring-2 focus-visible:ring-focus">
            <Logo className="text-xl" />
          </Link>
        </div>
      </header>
      <main className="mx-auto w-full max-w-3xl flex-1 px-4 py-8 md:px-6 md:py-12">{children}</main>
      <footer className="border-t border-border">
        <div className="mx-auto w-full max-w-3xl px-4 py-4 md:px-6"><LegalLinks /></div>
      </footer>
    </div>
  );
}
