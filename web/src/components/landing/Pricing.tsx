import { useFormatter, useTranslations } from "next-intl";
import { Check } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import type { Landing } from "@/lib/session";
import { cn } from "@/lib/utils";
import { PopularBadge, POPULAR_CARD } from "@/components/offers/PopularBadge";
import SectionHeading from "./SectionHeading";
import SubscribeButton from "./SubscribeButton";

const INCLUDES = ["auto", "editor", "export"] as const;

/** Clé de traduction d'un nom de formule de l'API : minuscules, sans accents ni espaces (« Découverte » → decouverte). */
export function planKey(name: string): string {
  return name.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "");
}

/** Tarifs : une carte par formule (`GET /landing` : heures de rediff analysées et clips par mois), celle marquée
 *  `popular` (config/landing.yaml) mise en avant ; packs réservés aux abonnés en dessous. */
export default function Pricing({ plans, packs = [], signedIn }: {
  plans: Landing["plans"]; packs?: NonNullable<Landing["packs"]>; signedIn: boolean;
}) {
  const t = useTranslations("landing.pricing");
  const format = useFormatter();
  // prix des packs à la langue (« 9,99 € », « €9.99 »)
  const packPrice = (eur: number) => t("price", {
    price: format.number(eur, { minimumFractionDigits: Number.isInteger(eur) ? 0 : 2, maximumFractionDigits: 2 }) });
  // nom traduit si la clé existe, sinon le nom fourni par l'API
  const planName = (name: string) => {
    const key = `planNames.${planKey(name)}` as "planNames.pro";
    return t.has(key) ? t(key) : name;
  };
  return (
    <section id="pricing" aria-labelledby="pricing-title" className="scroll-mt-20 border-y border-border bg-surface">
      <div className="mx-auto max-w-6xl px-4 py-16 md:px-6 md:py-24">
        <SectionHeading id="pricing-title" eyebrow={t("eyebrow")} title={t("title")} text={t("text")}
          extra={<Badge variant="secondary">{t("beta")}</Badge>} />
        <ul className="mx-auto mt-14 grid max-w-5xl items-stretch gap-6 md:grid-cols-3">
          {plans.map((p) => {
            const top = p.popular === true;
            return (
              <li key={p.name} className={top ? "relative z-10" : undefined}>
                <Card data-featured={top || undefined}
                  className={cn("relative h-full gap-0 p-6 shadow-none", top ? POPULAR_CARD : "bg-canvas")}>
                  {top && <PopularBadge label={t("popular")} />}
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="font-heading text-lg font-semibold">{planName(p.name)}</h3>
                  </div>
                  <p className="mt-4 flex items-baseline gap-1">
                    <span className="font-heading text-4xl font-bold tracking-tight">{t("price", { price: p.price_eur })}</span>
                    <span className="text-sm text-ink-muted">{t("perMonth")}</span>
                  </p>
                  <p className="mt-2 text-sm font-medium">{t("quota", { hours: p.hours, clips: p.clips })}</p>
                  <ul className="mt-6 flex flex-1 flex-col gap-3 border-t border-border pt-6 text-sm text-ink-muted">
                    {[t("hours", { hours: p.hours }), t("clips", { count: p.clips }),
                      ...INCLUDES.map((k) => t(`includes.${k}`))].map((line) => (
                      <li key={line} className="flex gap-2.5">
                        <Check aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-accent-ink" />{line}
                      </li>
                    ))}
                  </ul>
                  <SubscribeButton plan={p.key ?? planKey(p.name)} signedIn={signedIn} featured={top} />
                </Card>
              </li>
            );
          })}
        </ul>
        {packs.length > 0 && (
          <div className="mx-auto mt-10 flex max-w-5xl flex-col items-center gap-3 text-center">
            <p className="text-sm text-ink-muted">{t("packsText")}</p>
            <ul className="flex flex-wrap justify-center gap-2" aria-label={t("packsTitle")}>
              {packs.map((p) => (
                <li key={p.key} className="rounded-full border border-border bg-canvas px-4 py-1.5 text-sm">
                  <span className="font-medium">{p.clips ? t("packClips", { count: p.clips }) : t("packHours", { hours: p.hours ?? 0 })}</span>
                  <span className="text-ink-muted">{` · ${packPrice(p.price_eur)}`}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  );
}
