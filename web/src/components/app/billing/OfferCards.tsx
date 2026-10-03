"use client";
import { useFormatter, useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { type CatalogItem, euros } from "@/lib/billing";
import { cn } from "@/lib/utils";

/** Cartes des formules ou des packs (catalogue Stripe) ; `highlight` : carte mise en avant. */
export default function OfferCards({ kind, items, highlight, busy, onPick }: {
  kind: "plans" | "packs"; items: CatalogItem[]; highlight: string | null; busy: string | null;
  onPick: (key: string) => void;
}) {
  const t = useTranslations("billing");
  const format = useFormatter();
  const price = (cents: number) => t("price", {
    price: format.number(euros(cents), { minimumFractionDigits: cents % 100 ? 2 : 0, maximumFractionDigits: 2 }),
  });
  return (
    <ul className="grid gap-3 sm:grid-cols-3">
      {items.map((item) => {
        const name = kind === "plans" ? t(`planNames.${item.key}` as "planNames.pro") : t("packCredits", { count: item.credits });
        return (
          <li key={item.key}>
            <Card data-featured={item.key === highlight || undefined}
              className={cn("h-full gap-3 p-4 shadow-none", item.key === highlight ? "border-accent ring-1 ring-accent" : "bg-canvas")}>
              <h4 className="font-heading text-base font-semibold text-ink">{name}</h4>
              <p className="flex items-baseline gap-1">
                <span className="font-heading text-2xl font-bold text-ink">{price(item.amount_cents)}</span>
                {kind === "plans" && <span className="text-sm text-ink-muted">{t("perMonth")}</span>}
              </p>
              {kind === "plans" && <p className="text-sm text-ink-muted">{t("planCredits", { count: item.credits })}</p>}
              <Button className="mt-auto w-full" variant={item.key === highlight ? "primary" : "outline"}
                disabled={busy !== null} aria-busy={busy === item.key || undefined} onClick={() => onPick(item.key)}>
                {t(kind === "plans" ? "subscribe" : "buy")}
              </Button>
            </Card>
          </li>
        );
      })}
    </ul>
  );
}
