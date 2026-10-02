import { useTranslations } from "next-intl";
import { ArrowRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { BRAND } from "@/config/brand";
import { Link } from "@/i18n/navigation";
import type { Landing } from "@/lib/session";
import ProductPreview from "./ProductPreview";

/** Héros centré : pastille bêta, titre (mot clé en accent), sous-titre, deux boutons, aperçu des clips. */
export default function Hero({ signedIn, demo }: { signedIn: boolean; demo: Landing["demo"] }) {
  const t = useTranslations("landing.hero");
  return (
    <section aria-labelledby="hero-title" className="mx-auto max-w-6xl px-4 pt-16 pb-16 md:px-6 md:pt-24 md:pb-24">
      <div className="mx-auto max-w-3xl text-center">
        <Badge variant="outline" className="rounded-full px-3 py-1 text-ink-muted">
          <span aria-hidden="true" className="size-1.5 rounded-full bg-accent" />
          {t("badge")}
        </Badge>
        <h1 id="hero-title"
          className="mt-6 font-heading text-[clamp(2.25rem,6vw,3.75rem)] leading-[1.05] font-bold tracking-tight text-balance">
          {t.rich("title", { em: (chunks) => <em className="not-italic text-accent-ink">{chunks}</em> })}
        </h1>
        <p className="mx-auto mt-6 max-w-2xl text-lg text-ink-muted text-pretty">{t("text", { product: BRAND.name })}</p>
        <div className="mt-8 flex flex-col items-stretch justify-center gap-3 sm:flex-row sm:items-center">
          <Button asChild size="lg">
            {signedIn
              ? <Link href="/app">{t("open")}<ArrowRight aria-hidden="true" /></Link>
              : <Link href="/inscription">{t("primary")}<ArrowRight aria-hidden="true" /></Link>}
          </Button>
          <Button asChild size="lg" variant="outline"><a href="#how">{t("secondary")}</a></Button>
        </div>
        <p className="mt-4 text-sm text-ink-faint">{t("note")}</p>
      </div>
      <ProductPreview demo={demo} />
    </section>
  );
}
