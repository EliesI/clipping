import { useTranslations } from "next-intl";
import SectionHeading from "./SectionHeading";

export const STEPS = ["link", "cut", "edit"] as const;

/** Bande « comment ça marche » : trois étapes numérotées. */
export default function HowItWorks() {
  const t = useTranslations("landing.how");
  return (
    <section id="how" aria-labelledby="how-title" className="scroll-mt-20 border-y border-border bg-surface">
      <div className="mx-auto max-w-6xl px-4 py-16 md:px-6 md:py-24">
        <SectionHeading id="how-title" eyebrow={t("eyebrow")} title={t("title")} />
        <ol className="mt-12 grid gap-8 md:grid-cols-3 md:gap-10">
          {STEPS.map((k, i) => (
            <li key={k} className="flex gap-4 md:flex-col">
              <span aria-hidden="true"
                className="grid size-10 shrink-0 place-items-center rounded-full border border-border-strong font-heading text-sm font-bold text-accent-ink">
                {i + 1}
              </span>
              <div>
                <h3 className="font-heading text-lg font-semibold">{t(`steps.${k}.title`)}</h3>
                <p className="mt-1.5 text-ink-muted">{t(`steps.${k}.text`)}</p>
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
