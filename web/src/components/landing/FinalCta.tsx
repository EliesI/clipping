import { useTranslations } from "next-intl";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";
import LinkPrompt from "./LinkPrompt";
import Reveal from "./Reveal";

/** Appel final : encadré violet à halos, la barre « Colle ton lien » et un accès direct au compte. */
export default function FinalCta({ signedIn }: { signedIn: boolean }) {
  const t = useTranslations("landing.cta");
  return (
    <section aria-labelledby="cta-title" className="mx-auto max-w-6xl px-4 pb-16 md:px-6 md:pb-24">
      <Reveal className="relative isolate overflow-hidden rounded-[2rem] bg-linear-to-br from-accent to-accent-hover px-6 py-14 text-center text-white shadow-overlay md:px-14 md:py-20">
        <span aria-hidden="true" className="absolute -top-24 -right-24 -z-10 size-96 rounded-full bg-accent-soft/30 blur-3xl" />
        <span aria-hidden="true" className="absolute -bottom-24 -left-24 -z-10 size-96 rounded-full bg-info/30 blur-3xl" />
        <h2 id="cta-title" className="mx-auto max-w-3xl font-heading text-3xl font-bold tracking-tight text-balance md:text-5xl">{t("title")}</h2>
        <p className="mx-auto mt-4 max-w-xl opacity-90 md:text-lg">{t("text")}</p>
        <div className="mx-auto mt-8 max-w-xl"><LinkPrompt signedIn={signedIn} onAccent /></div>
        <div className="mt-5">
          <Button asChild variant="ghost" className="text-current hover:bg-scrim hover:text-current">
            {signedIn
              ? <Link href="/app">{t("open")}<ArrowRight aria-hidden="true" /></Link>
              : <Link href="/inscription">{t("button")}<ArrowRight aria-hidden="true" /></Link>}
          </Button>
        </div>
        <p className="mt-3 text-sm opacity-80">{t("note")}</p>
      </Reveal>
    </section>
  );
}
