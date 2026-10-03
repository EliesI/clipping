"use client";
import { useFormatter, useTranslations } from "next-intl";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { PopularBadge, POPULAR_CARD } from "@/components/offers/PopularBadge";
import { basePack, type CatalogItem, centsPerCredit, euros, savingPercent } from "@/lib/billing";
import { cn } from "@/lib/utils";

/** Cartes des formules ou des packs (catalogue Stripe). `popular` vient du catalogue ; `current` : formule de
 *  l'utilisateur ; `locked` (packs sans abonnement actif) : bouton remplacé par « Réservé aux abonnés ». */
export default function OfferCards({ kind, items, current = null, locked = false, busy, onPick }: {
  kind: "plans" | "packs"; items: CatalogItem[]; current?: string | null; locked?: boolean; busy: string | null;
  onPick: (key: string) => void;
}) {
  const t = useTranslations("billing");
  const format = useFormatter();
  const price = (cents: number) => t("price", {
    price: format.number(euros(cents), { minimumFractionDigits: cents % 100 ? 2 : 0, maximumFractionDigits: 2 }),
  });
  const base = kind === "packs" ? basePack(items) : undefined;
  return (
    <ul className="grid gap-x-4 gap-y-6 pt-3 sm:grid-cols-3 lg:gap-x-6">
      {items.map((item) => {
        const isPlan = kind === "plans";
        const name = isPlan ? t(`planNames.${item.key}` as "planNames.pro") : t("packCredits", { count: item.credits });
        const popular = item.popular === true;
        const isCurrent = isPlan && item.key === current;
        const saving = savingPercent(item, base);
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
              {isPlan ? <p className="text-sm text-ink-muted">{t("planCredits", { count: item.credits })}</p> : (
                <p className="flex flex-wrap items-center gap-2 text-sm text-ink-muted">
                  <span>{t("perCredit", { price: format.number(centsPerCredit(item), { minimumFractionDigits: 1, maximumFractionDigits: 1 }) })}</span>
                  {saving > 0 && (
                    <Badge variant="secondary" className="bg-success text-success-ink">
                      <span aria-hidden="true">{t("saving", { percent: saving })}</span>
                      <span className="sr-only">{t("savingLabel", { percent: saving, base: base?.credits ?? 0 })}</span>
                    </Badge>
                  )}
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
