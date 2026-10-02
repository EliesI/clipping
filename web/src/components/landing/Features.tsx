import { useTranslations } from "next-intl";
import { Captions, Crop, Link2, ListChecks, type LucideIcon, Sparkles, SlidersHorizontal } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import SectionHeading from "./SectionHeading";

type Key = "moments" | "framing" | "subtitles" | "editor" | "sources" | "campaign";

export const FEATURES: { key: Key; icon: LucideIcon; soon?: boolean }[] = [
  { key: "moments", icon: Sparkles },
  { key: "framing", icon: Crop },
  { key: "subtitles", icon: Captions },
  { key: "editor", icon: SlidersHorizontal },
  { key: "sources", icon: Link2 },
  { key: "campaign", icon: ListChecks, soon: true },
];

/** Grille de fonctionnalités : cartes sobres (icône lucide, titre, texte). */
export default function Features() {
  const t = useTranslations("landing.features");
  return (
    <section id="features" aria-labelledby="features-title" className="scroll-mt-20">
      <div className="mx-auto max-w-6xl px-4 py-16 md:px-6 md:py-24">
        <SectionHeading id="features-title" eyebrow={t("eyebrow")} title={t("title")} text={t("text")} />
        <ul className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map(({ key, icon: Icon, soon }) => (
            <li key={key}>
              <Card className="h-full gap-0 p-6 shadow-none">
                <span aria-hidden="true" className="grid size-10 place-items-center rounded-md bg-accent-soft text-accent-ink">
                  <Icon className="size-5" />
                </span>
                <h3 className="mt-5 flex flex-wrap items-center gap-2 font-heading text-base font-semibold">
                  {t(`items.${key}.title`)}
                  {soon && <Badge variant="secondary">{t("soon")}</Badge>}
                </h3>
                <p className="mt-2 text-sm text-ink-muted">{t(`items.${key}.text`)}</p>
              </Card>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
