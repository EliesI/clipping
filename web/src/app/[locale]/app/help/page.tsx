import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import FeedbackForm from "@/components/app/FeedbackForm";
import PageHeader from "@/components/app/PageHeader";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import type { Locale } from "@/i18n/routing";

type Props = { params: Promise<{ locale: string }> };
const FAQ = ["how", "edit", "price", "format", "account"] as const;

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "help" });
  return { title: t("title") };
}

// accès garanti par app/layout.tsx (requireUser)
export default async function Help({ params }: Props) {
  const locale = (await params).locale as Locale;
  setRequestLocale(locale);
  const t = await getTranslations("help");
  return (
    <div className="flex flex-col gap-8">
      <PageHeader title={t("title")} description={t("subtitle")} />
      <section aria-labelledby="faq-title" className="flex flex-col gap-3">
        <h2 id="faq-title" className="font-heading text-lg font-bold">{t("faqTitle")}</h2>
        <Accordion type="single" collapsible className="max-w-2xl rounded-lg border border-border bg-surface px-4">
          {FAQ.map((k) => (
            <AccordionItem key={k} value={k}>
              <AccordionTrigger>{t(`faq.${k}.q`)}</AccordionTrigger>
              <AccordionContent>{t(`faq.${k}.a`)}</AccordionContent>
            </AccordionItem>
          ))}
        </Accordion>
      </section>
      <section aria-labelledby="feedback-title" className="flex flex-col gap-3">
        <h2 id="feedback-title" className="font-heading text-lg font-bold">{t("feedback.title")}</h2>
        <p className="text-sm text-ink-muted">{t("feedback.text")}</p>
        <FeedbackForm page={`/${locale}/app/help`} />
      </section>
    </div>
  );
}
