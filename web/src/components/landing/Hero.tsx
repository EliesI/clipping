import { useTranslations } from "next-intl";
import { ArrowRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { BRAND } from "@/config/brand";
import { Link } from "@/i18n/navigation";
import type { Landing } from "@/lib/session";
import DemoCarousel from "./DemoCarousel";
import HeroBackground from "./HeroBackground";
import HeroIntro from "./HeroIntro";
import LinkPrompt from "./LinkPrompt";
import Reveal from "./Reveal";

/** Héros : fond animé aux couleurs de la marque, titre court (mot clé en dégradé), barre « Colle ton lien »,
 *  liens secondaires, puis le carrousel des clips de démo. */
export default function Hero({ signedIn, demo }: { signedIn: boolean; demo: Landing["demo"] }) {
  const t = useTranslations("landing.hero");
  return (
    <section aria-labelledby="hero-title" className="relative isolate overflow-hidden bg-hero px-4 pt-16 pb-28 text-hero-ink md:px-6 md:pt-24 md:pb-32">
      <HeroBackground />
      <div className="mx-auto max-w-3xl text-center">
        <Reveal>
          <Badge variant="outline" className="rounded-full border-hero-ink/20 bg-hero/60 px-3 py-1 text-hero-ink backdrop-blur">
            <span aria-hidden="true" className="size-1.5 animate-pulse rounded-full bg-accent" />
            {t("badge")}
          </Badge>
        </Reveal>
        <HeroIntro lead={t("titleLead")} accent={t("titleAccent")}>
          <p className="mx-auto mt-5 max-w-2xl text-lg text-hero-muted text-pretty">
            {t("text", { product: BRAND.name })}
          </p>
          <div className="mx-auto mt-8 max-w-2xl">
            <LinkPrompt signedIn={signedIn} />
          </div>
          <div className="mt-5 flex flex-col items-stretch justify-center gap-3 sm:flex-row sm:items-center">
            <Button asChild variant="ghost" className="text-hero-ink hover:bg-hero-ink/10 hover:text-hero-ink">
              {signedIn
                ? <Link href="/app">{t("open")}<ArrowRight aria-hidden="true" /></Link>
                : <Link href="/inscription">{t("primary")}<ArrowRight aria-hidden="true" /></Link>}
            </Button>
            <Button asChild variant="ghost" className="text-hero-ink hover:bg-hero-ink/10 hover:text-hero-ink"><a href="#how">{t("secondary")}</a></Button>
          </div>
          <p className="mt-3 text-sm text-hero-muted">{t("note")}</p>
        </HeroIntro>
      </div>
      <DemoCarousel demo={demo} />
    </section>
  );
}
