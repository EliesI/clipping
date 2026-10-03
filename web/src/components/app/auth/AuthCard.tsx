import { useTranslations } from "next-intl";
import Logo from "@/components/app/Logo";
import LegalLinks from "@/components/legal/LegalLinks";
import { Card } from "@/components/ui/card";
import { Link } from "@/i18n/navigation";

/** Carte centrée des écrans hors connexion (mot de passe oublié, nouveau mot de passe, confirmation d'adresse). */
export default function AuthCard({ title, subtitle, children }: {
  title: string; subtitle?: string; children: React.ReactNode;
}) {
  const tc = useTranslations("common");
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center bg-canvas px-4 py-6 md:p-10">
      <div className="flex w-full max-w-md flex-col gap-6">
        <Card className="flex flex-col gap-6 p-6 md:p-8">
          <div className="flex flex-col items-center gap-2 text-center">
            <Link href="/" aria-label={tc("home")} className="mb-2 rounded-md outline-none focus-visible:ring-2 focus-visible:ring-focus">
              <Logo className="text-2xl" />
            </Link>
            <h1 className="font-heading text-2xl font-bold text-ink">{title}</h1>
            {subtitle && <p className="text-sm text-balance text-ink-muted">{subtitle}</p>}
          </div>
          {children}
        </Card>
        <LegalLinks className="flex justify-center" />
      </div>
    </main>
  );
}
