"use client";
import { useFormatter, useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { PopularBadge, POPULAR_CARD } from "@/components/offers/PopularBadge";
import { type CatalogItem, euros, hoursLabel, unitPrice } from "@/lib/billing";
import { cn } from "@/lib/utils";

/** Cartes des formules (heures de rediff et clips par mois) ou des packs (clips ou heures en plus, avec leur prix
 *  unitaire), d'après le catalogue Stripe. `popular` vient du catalogue ; `current` : formule de l'utilisateur ;
 *  `locked` (packs sans abonnement actif) : bouton remplacé par « Réservé aux abonnés ». */
export default function OfferCards({ kind, items, current = null, locked = false, busy, onPick }: {
  kind: "plans" | "packs"; items: CatalogItem[]; current?: string | null; locked?: boolean; busy: string | null;
  onPick: (key: string) => void;
}) {
  const t = useTranslations("billing");
  const format = useFormatter();
  const price = (cents: number) => t("price", {
    price: format.number(euros(cents), { minimumFractionDigits: cents % 100 ? 2 : 0, maximumFractionDigits: 2 }),
  });
  return (
    <ul className="grid gap-x-4 gap-y-6 pt-3 sm:grid-cols-3 lg:gap-x-6">
      {items.map((item) => {
        const isPlan = kind === "plans";
        const name = isPlan ? t(`planNames.${item.key}` as "planNames.pro")
          : item.clips > 0 ? t("packClips", { count: item.clips }) : t("packHours", { hours: hoursLabel(item.minutes) });
        const popular = item.popular === true;
        const isCurrent = isPlan && item.key === current;
        const unit = isPlan ? null : unitPrice(item);
        return (
          <li key={item.key} className={popular ? "relative z-10" : undefined}>
            <Card data-popular={popular || undefined} data-current={isCurrent || undefined}
              className={cn("relative h-full gap-3 p-5 shadow-none", popular ? POPULAR_CARD : "bg-canvas", popular && !isPlan && "p-6")}>
              {popular && <PopularBadge label={t("popular")} />}
              <h3 className="font-heading text-base font-semibold text-ink">{name}</h3>
              <p className="flex items-baseline gap-1">
                <span className="font-heading text-3xl font-bold text-ink">{price(item.amount_cents)}</span>
                {isPlan && <span className="text-sm text-ink-muted">{t("perMonth")}</span>}
              </p>
              {isPlan ? (
                <p className="text-sm text-ink-muted">{t("planQuota", { hours: hoursLabel(item.minutes), clips: item.clips })}</p>
              ) : unit && (
                <p className="text-sm text-ink-muted">
                  {t(unit.per === "clip" ? "perClip" : "perHour", {
                    price: format.number(euros(unit.cents), { minimumFractionDigits: 2, maximumFractionDigits: 2 }) })}
                </p>
              )}
              <div className="mt-auto flex flex-col gap-2 pt-2">
                {locked ? (
                  <>
                    <Button className="w-full" variant="outline" disabled>{t("subscribersOnly")}</Button>
                    <a href="#plans" className="inline-flex min-h-10 items-center justify-center rounded-sm text-sm text-accent-ink underline-offset-4 hover:underline md:min-h-6">
                      {t("seePlans")}
                    </a>
                  </>
                ) : (
                  <Button className="w-full" variant={popular ? "primary" : "outline"}
                    disabled={busy !== null || isCurrent} aria-busy={busy === item.key || undefined} onClick={() => onPick(item.key)}>
                    {isCurrent ? t("currentPlan") : t(isPlan ? (current ? "changePlan" : "subscribe") : "buy")}
                  </Button>
                )}
              </div>
            </Card>
          </li>
        );
      })}
    </ul>
  );
}
