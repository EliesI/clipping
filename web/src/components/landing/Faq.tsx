import { useTranslations } from "next-intl";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { BRAND } from "@/config/brand";
import SectionHeading from "./SectionHeading";

export const QUESTIONS = ["quota", "packs", "sources", "edit", "platforms", "beta"] as const;

/** FAQ courte en accordéon (une réponse ouverte à la fois). */
export default function Faq() {
  const t = useTranslations("landing.faq");
  return (
    <section id="faq" aria-labelledby="faq-title" className="scroll-mt-20">
      <div className="mx-auto max-w-3xl px-4 py-16 md:px-6 md:py-24">
        <SectionHeading id="faq-title" eyebrow={t("eyebrow")} title={t("title")} />
        <Accordion type="single" collapsible className="mt-10 border-t border-border">
          {QUESTIONS.map((k) => (
            <AccordionItem key={k} value={k} className="border-border">
              <AccordionTrigger className="text-base">{t(`items.${k}.q`)}</AccordionTrigger>
              <AccordionContent className="text-base text-ink-muted">{t(`items.${k}.a`, { product: BRAND.name })}</AccordionContent>
            </AccordionItem>
          ))}
        </Accordion>
      </div>
    </section>
  );
}
