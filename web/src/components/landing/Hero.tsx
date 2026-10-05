import { useTranslations } from "next-intl";
import { ArrowRight } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { BRAND } from "@/config/brand";
import { Link } from "@/i18n/navigation";
import type { Landing } from "@/lib/session";
import DemoCarousel from "./DemoCarousel";
import HeroBackground from "./HeroBackground";
import LinkPrompt from "./LinkPrompt";
import Reveal from "./Reveal";

/** Héros : fond animé aux couleurs de la marque, titre court (mot clé en dégradé), barre « Colle ton lien »,
 *  liens secondaires, puis le carrousel des clips de démo. */
export default function Hero({ signedIn, demo }: { signedIn: boolean; demo: Landing["demo"] }) {
  const t = useTranslations("landing.hero");
  return (
    <section aria-labelledby="hero-title" className="relative isolate px-4 pt-16 pb-16 md:px-6 md:pt-24 md:pb-24">
      <HeroBackground />
      <div className="mx-auto max-w-3xl text-center">
        <Reveal>
          <Badge variant="outline" className="rounded-full bg-surface/70 px-3 py-1 text-ink-muted backdrop-blur">
            <span aria-hidden="true" className="size-1.5 animate-pulse rounded-full bg-accent" />
            {t("badge")}
          </Badge>
        </Reveal>
        <Reveal as="h1" delay={0.05}>
          <span id="hero-title"
            className="mt-6 block font-heading text-[clamp(2.25rem,6vw,4rem)] leading-[1.05] font-bold tracking-tight text-balance">
            {t.rich("title", { em: (chunks) => (
              <em className="bg-linear-to-r from-accent to-accent-ink bg-clip-text not-italic text-transparent">{chunks}</em>
            ) })}
          </span>
        </Reveal>
        <Reveal as="p" delay={0.12} className="mx-auto mt-5 max-w-2xl text-lg text-ink-muted text-pretty">
          {t("text", { product: BRAND.name })}
        </Reveal>
        <Reveal delay={0.2} className="mx-auto mt-8 max-w-2xl">
          <LinkPrompt signedIn={signedIn} />
        </Reveal>
        <Reveal delay={0.28} className="mt-5 flex flex-col items-stretch justify-center gap-3 sm:flex-row sm:items-center">
          <Button asChild variant="ghost">
            {signedIn
              ? <Link href="/app">{t("open")}<ArrowRight aria-hidden="true" /></Link>
              : <Link href="/inscription">{t("primary")}<ArrowRight aria-hidden="true" /></Link>}
          </Button>
          <Button asChild variant="ghost"><a href="#how">{t("secondary")}</a></Button>
        </Reveal>
        <p className="mt-3 text-sm text-ink-faint">{t("note")}</p>
      </div>
      <DemoCarousel demo={demo} />
    </section>
  );
}
