"use client";
import { useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { navigation } from "@/lib/api";
import {
  BillingError, type BillingInfo, fetchBilling, hoursLabel, openPortal, type Pack, type Plan, startCheckout,
} from "@/lib/billing";
import HistoryTable from "./HistoryTable";
import OfferCards from "./OfferCards";

/** Page Abonnement : situation, soldes (heures de rediff et clips), packs mis en avant, formules (Checkout, portail
 *  Stripe), historique. */
export default function BillingPanel({ initial }: { initial: BillingInfo }) {
  const t = useTranslations("billing");
  const format = useFormatter();
  const [info, setInfo] = useState(initial);
  const subscribed = info.status === "active" || info.status === "past_due";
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

  // minutes d'analyse affichées en heures (« 6 h 40 »), clips tels quels
  const balances = [
    { key: "minutes", label: t("hoursTitle"), fmt: hoursLabel, pot: info.balance.minutes },
    { key: "clips", label: t("clipsTitle"), fmt: String, pot: info.balance.clips },
  ];
  return (
    <div className="flex flex-col gap-6">
      <section aria-labelledby="billing-plan" className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h2 id="billing-plan" className="text-sm text-ink-muted">{t("plan")}</h2>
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

      <div className="flex flex-col gap-2">
        <dl className="grid gap-3 sm:grid-cols-2">
          {balances.map((b) => (
            <div key={b.key} className="rounded-lg border border-border bg-canvas p-4">
              <dt className="text-sm text-ink-muted">{b.label}</dt>
              <dd data-testid={`balance-${b.key}`} className="mt-1 font-heading text-2xl font-bold tabular-nums text-ink">{b.fmt(b.pot.total)}</dd>
              <dd className="mt-1 text-xs text-ink-muted tabular-nums">
                {t("split", { monthly: b.fmt(b.pot.monthly), pack: b.fmt(b.pot.pack) })}
              </dd>
            </div>
          ))}
        </dl>
        <p className="text-xs text-ink-muted">{t("balanceHint")}</p>
      </div>

      {info.status !== null && (
        <div>
          <Button variant="outline" disabled={busy !== null} aria-busy={busy === "portal" || undefined}
            onClick={() => go("portal", openPortal)}>{t("manage")}</Button>
        </div>
      )}

      {info.catalog === null ? (
        <p role="alert" className="text-sm text-danger-ink">{t("errors.billing_unavailable")}</p>
      ) : (
        <>
          <section id="packs" aria-labelledby="billing-packs" className="flex scroll-mt-20 flex-col gap-3">
            <div>
              <h2 id="billing-packs" className="font-heading text-lg font-semibold text-ink">{t("packsTitle")}</h2>
              <p className="text-sm text-ink-muted">{t(info.status === "active" ? "packsText" : "packsOnlySubscribers")}</p>
            </div>
            <OfferCards kind="packs" items={info.catalog.packs} locked={info.status !== "active"} busy={busy}
              onPick={(key) => go(key, () => startCheckout({ pack: key as Pack }))} />
          </section>

          <section id="plans" aria-labelledby="billing-plans" className="flex scroll-mt-20 flex-col gap-3">
            <div>
              <h2 id="billing-plans" className="font-heading text-lg font-semibold text-ink">{t("plansTitle")}</h2>
              <p className="text-sm text-ink-muted">{t("plansText")}</p>
            </div>
            <OfferCards kind="plans" items={info.catalog.plans} current={subscribed ? info.plan : null} busy={busy}
              onPick={(key) => go(key, () => (subscribed ? openPortal() : startCheckout({ plan: key as Plan })))} />
          </section>
        </>
      )}

      <section aria-labelledby="billing-history" className="flex flex-col gap-3">
        <h2 id="billing-history" className="font-heading text-lg font-semibold text-ink">{t("history")}</h2>
        <HistoryTable entries={info.entries} page={info.page} hasMore={info.has_more} onPage={page} />
      </section>
    </div>
  );
}
