import { useTranslations } from "next-intl";
import { Check } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Link } from "@/i18n/navigation";
import type { Landing } from "@/lib/session";
import { cn } from "@/lib/utils";
import SectionHeading from "./SectionHeading";

const INCLUDES = ["auto", "editor", "export"] as const;

/** Clé de traduction d'un nom de formule de l'API : minuscules, sans accents ni espaces (« Découverte » → decouverte). */
export function planKey(name: string): string {
  return name.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "");
}

/** Tarifs : une carte par formule (`GET /landing`), celle du milieu mise en avant. */
export default function Pricing({ plans, signedIn }: { plans: Landing["plans"]; signedIn: boolean }) {
  const t = useTranslations("landing.pricing");
  // nom traduit si la clé existe, sinon le nom fourni par l'API
  const planName = (name: string) => {
    const key = `planNames.${planKey(name)}` as "planNames.pro";
    return t.has(key) ? t(key) : name;
  };
  const featured = Math.floor((plans.length - 1) / 2);
  return (
    <section id="pricing" aria-labelledby="pricing-title" className="scroll-mt-20 border-y border-border bg-surface">
      <div className="mx-auto max-w-6xl px-4 py-16 md:px-6 md:py-24">
        <SectionHeading id="pricing-title" eyebrow={t("eyebrow")} title={t("title")} text={t("text")}
          extra={<Badge variant="secondary">{t("beta")}</Badge>} />
        <ul className="mx-auto mt-12 grid max-w-5xl items-stretch gap-6 md:grid-cols-3">
          {plans.map((p, i) => {
            const top = i === featured && plans.length > 1;
            return (
              <li key={p.name}>
                <Card data-featured={top || undefined}
                  className={cn("relative h-full gap-0 p-6 shadow-none", top ? "border-accent shadow-soft ring-1 ring-accent" : "bg-canvas")}>
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="font-heading text-lg font-semibold">{planName(p.name)}</h3>
                    {top && <Badge>{t("popular")}</Badge>}
                  </div>
                  <p className="mt-4 flex items-baseline gap-1">
                    <span className="font-heading text-4xl font-bold tracking-tight">{t("price", { price: p.price_eur })}</span>
                    <span className="text-sm text-ink-muted">{t("perMonth")}</span>
                  </p>
                  <p className="mt-2 text-sm font-medium">{t("credits", { count: p.credits })}</p>
                  <ul className="mt-6 flex flex-1 flex-col gap-3 border-t border-border pt-6 text-sm text-ink-muted">
                    {[t("minutes", { count: p.credits }), ...INCLUDES.map((k) => t(`includes.${k}`))].map((line) => (
                      <li key={line} className="flex gap-2.5">
                        <Check aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-accent-ink" />{line}
                      </li>
                    ))}
                  </ul>
                  <Button asChild variant={top ? "primary" : "outline"} className="mt-8 w-full">
                    {signedIn ? <Link href="/app">{t("open")}</Link> : <Link href="/inscription">{t("cta")}</Link>}
                  </Button>
                </Card>
              </li>
            );
          })}
        </ul>
      </div>
    </section>
  );
}
