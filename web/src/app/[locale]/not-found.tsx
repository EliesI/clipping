import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";

// notFound() appelé par une page sous [locale] : rendu dans la mise en page de la langue (pas de <html> ici).
// Les adresses sans aucune route sont servies par app/global-not-found.tsx.
export default function NotFound() {
  const t = useTranslations();
  return (
    <main className="mx-auto flex min-h-[60vh] max-w-md flex-col items-center justify-center gap-4 px-4 text-center">
      <p className="font-heading text-5xl font-bold text-accent-ink">404</p>
      <h1 className="font-heading text-xl font-bold text-ink">{t("errors.notFoundTitle")}</h1>
      <p className="text-ink-muted">{t("errors.notFoundText")}</p>
      <Button asChild variant="secondary"><Link href="/">{t("common.backHome")}</Link></Button>
    </main>
  );
}
