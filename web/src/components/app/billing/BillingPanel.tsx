"use client";
import { useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { navigation } from "@/lib/api";
import { BillingError, type BillingInfo, fetchBilling, openPortal, type Pack, type Plan, startCheckout } from "@/lib/billing";
import HistoryTable from "./HistoryTable";
import OfferCards from "./OfferCards";

/** Paramètres → Facturation : formule, soldes, Checkout (formule ou pack), portail Stripe, historique. */
export default function BillingPanel({ initial, initialPlan }: { initial: BillingInfo; initialPlan: Plan | null }) {
  const t = useTranslations("billing");
  const format = useFormatter();
  const [info, setInfo] = useState(initial);
  const subscribed = info.status === "active" || info.status === "past_due";
  const [shown, setShown] = useState<"plans" | "packs" | null>(initialPlan && !subscribed ? "plans" : null);
  const [busy, setBusy] = useState<string | null>(null);
  const date = (iso: string) => format.dateTime(new Date(iso), { dateStyle: "long" });
  const planName = (p: Plan) => t(`planNames.${p}`);

  async function go(key: string, action: () => Promise<string>) {
    setBusy(key);
    try {
      navigation.go(await action());
    } catch (e) {
      const code = e instanceof BillingError ? e.code : "generic";
      toast.error(t.has(`errors.${code}` as "errors.generic") ? t(`errors.${code}` as "errors.generic") : t("errors.generic"));
      setBusy(null);
    }
  }

  async function page(n: number) {
    try {
      setInfo(await fetchBilling(n));
    } catch {
      toast.error(t("errors.generic"));
    }
  }

  const balances = [
    { key: "monthly", label: t("monthly"), hint: t("monthlyHint"), value: info.balance.monthly },
    { key: "pack", label: t("pack"), hint: t("packHint"), value: info.balance.pack },
    { key: "total", label: t("total"), hint: t("totalHint"), value: info.balance.total },
  ];
  return (
    <div className="flex flex-col gap-6">
      <section aria-labelledby="billing-plan" className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 id="billing-plan" className="text-sm text-ink-muted">{t("plan")}</h3>
          <span className="font-heading text-lg font-semibold text-ink">{info.plan ? planName(info.plan) : t("noPlan")}</span>
          {info.status && <Badge variant={info.status === "active" ? "secondary" : "outline"}>{t(`status.${info.status}`)}</Badge>}
        </div>
        {info.current_period_end && info.status === "active" && (
          <p className="text-sm text-ink-muted">
            {t(info.cancel_at_period_end ? "endsOn" : "renewsOn", { date: date(info.current_period_end) })}
          </p>
        )}
        {info.pending_plan && info.current_period_end && (
          <p className="text-sm text-ink-muted">{t("pendingPlan", { plan: planName(info.pending_plan), date: date(info.current_period_end) })}</p>
        )}
        {info.status === "past_due" && <p className="text-sm text-warning-ink">{t("pastDueHint")}</p>}
        {info.unlimited && <p className="text-sm text-info-ink">{t("unlimited")}</p>}
      </section>

      <dl className="grid gap-3 sm:grid-cols-3">
        {balances.map((b) => (
          <div key={b.key} className="rounded-lg border border-border bg-canvas p-4">
            <dt className="text-sm text-ink-muted">{b.label}</dt>
            <dd data-testid={`balance-${b.key}`} className="mt-1 font-heading text-2xl font-bold tabular-nums text-ink">{b.value}</dd>
            <dd className="mt-1 text-xs text-ink-muted">{b.hint}</dd>
          </div>
        ))}
      </dl>

      <div className="flex flex-wrap gap-2">
        {!subscribed && (
          <Button onClick={() => setShown(shown === "plans" ? null : "plans")} aria-expanded={shown === "plans"}>
            {t("choosePlan")}
          </Button>
        )}
        {info.status === "active" && (
          <Button variant="outline" onClick={() => setShown(shown === "packs" ? null : "packs")} aria-expanded={shown === "packs"}>
            {t("buyCredits")}
          </Button>
        )}
        {info.status !== null && (
          <Button variant="outline" disabled={busy !== null} aria-busy={busy === "portal" || undefined}
            onClick={() => go("portal", openPortal)}>{t("manage")}</Button>
        )}
      </div>

      {shown && (
        <section aria-labelledby="billing-offers" className="flex flex-col gap-3">
          <div>
            <h3 id="billing-offers" className="font-heading text-base font-semibold text-ink">
              {t(shown === "plans" ? "plansTitle" : "packsTitle")}
            </h3>
            <p className="text-sm text-ink-muted">{t(shown === "plans" ? "plansText" : "packsText")}</p>
          </div>
          {info.catalog === null ? (
            <p role="alert" className="text-sm text-danger-ink">{t("errors.billing_unavailable")}</p>
          ) : (
            <OfferCards kind={shown} items={shown === "plans" ? info.catalog.plans : info.catalog.packs}
              highlight={shown === "plans" ? initialPlan ?? "clippeur" : null} busy={busy}
              onPick={(key) => go(key, () => startCheckout(shown === "plans" ? { plan: key as Plan } : { pack: key as Pack }))} />
          )}
        </section>
      )}

      <section aria-labelledby="billing-history" className="flex flex-col gap-3">
        <h3 id="billing-history" className="font-heading text-base font-semibold text-ink">{t("history")}</h3>
        <HistoryTable entries={info.entries} page={info.page} hasMore={info.has_more} onPage={page} />
      </section>
    </div>
  );
}
