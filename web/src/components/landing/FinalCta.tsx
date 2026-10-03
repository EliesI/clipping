import { useTranslations } from "next-intl";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";

/** Appel final : encadré sobre, un seul bouton. */
export default function FinalCta({ signedIn }: { signedIn: boolean }) {
  const t = useTranslations("landing.cta");
  return (
    <section aria-labelledby="cta-title" className="mx-auto max-w-6xl px-4 pb-16 md:px-6 md:pb-24">
      <div className="rounded-lg border border-border bg-surface px-6 py-12 text-center shadow-soft md:py-16">
        <h2 id="cta-title" className="font-heading text-3xl font-bold tracking-tight text-balance md:text-4xl">{t("title")}</h2>
        <p className="mx-auto mt-4 max-w-xl text-ink-muted md:text-lg">{t("text")}</p>
        <Button asChild size="lg" className="mt-8">
          {signedIn
            ? <Link href="/app">{t("open")}<ArrowRight aria-hidden="true" /></Link>
            : <Link href="/inscription">{t("button")}<ArrowRight aria-hidden="true" /></Link>}
        </Button>
      </div>
    </section>
  );
}
