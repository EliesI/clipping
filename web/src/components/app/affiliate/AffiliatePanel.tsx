"use client";
import { useState } from "react";
import { useFormatter, useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import CopyButton from "@/components/app/CopyButton";
import { navigation } from "@/lib/api";
import { type AffiliateInfo, euros, openDashboard, startConnect } from "@/lib/affiliate";
import { BillingError } from "@/lib/billing";

/** Page Affiliation : lien et code à partager, chiffres, commissions, versements, compte Stripe des virements. */
export default function AffiliatePanel({ info }: { info: AffiliateInfo }) {
  const t = useTranslations("affiliate");
  const locale = useLocale();
  const format = useFormatter();
  const [busy, setBusy] = useState(false);
  const eur = (c: number) => euros(c, locale);
  const date = (iso: string) => format.dateTime(new Date(iso), { dateStyle: "medium" });
  const copy = { copy: t("copy"), copied: t("copied"), failed: t("copyFailed") };
  const s = info.stats;

  async function connect(action: () => Promise<string> = startConnect) {
    setBusy(true);
    try {
      navigation.go(await action());
    } catch (e) {
      toast.error(t(e instanceof BillingError && e.code === "billing_unavailable" ? "errors.unavailable" : "errors.generic"));
      setBusy(false);
    }
  }

  const terms = [
    t("termsRate", { rate: info.rate }),
    info.months === null ? t("termsLifetime") : t("termsMonths", { months: info.months }),
    t("termsHold", { days: info.hold_days }),
  ].join(" · ");
  const figures = [
    { key: "clicks", label: t("clicks"), value: String(s.clicks), hint: t("clicks30", { n: s.clicks_30d }) },
    { key: "signups", label: t("signups"), value: String(s.signups), hint: t("signupsHint") },
    { key: "paying", label: t("paying"), value: String(s.paying), hint: t("payingHint") },
  ];
  const money = [
    { key: "pending", label: t("pending"), value: eur(s.pending_cents), hint: t("pendingHint", { days: info.hold_days }) },
    { key: "due", label: t("due"), value: eur(s.due_cents), hint: t("dueHint") },
    { key: "paid", label: t("paid"), value: eur(s.paid_cents), hint: t("paidHint") },
  ];

  return (
    <div className="flex flex-col gap-8">
      {info.status === "paused" && <p className="text-sm text-warning-ink">{t("paused")}</p>}

      <section aria-labelledby="aff-share" className="flex flex-col gap-3">
        <h2 id="aff-share" className="font-heading text-lg font-semibold text-ink">{t("share")}</h2>
        <p className="text-sm text-ink-muted">{terms}</p>
        <div className="flex flex-col gap-3 rounded-lg border border-border bg-canvas p-4">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm text-ink-muted">{t("link")}</span>
            <code data-testid="aff-link" className="min-w-0 break-all rounded bg-surface-raised px-2 py-1 text-sm text-ink">{info.link}</code>
            <CopyButton text={info.link} labels={copy} />
          </div>
          {info.code && (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm text-ink-muted">{t("code")}</span>
              <code data-testid="aff-code" className="rounded bg-surface-raised px-2 py-1 text-sm font-semibold text-ink">{info.code}</code>
              <CopyButton text={info.code} labels={copy} />
              <span className="text-sm text-ink-muted">
                {info.discount_months > 1
                  ? t("codeHintMonths", { percent: info.discount_percent, months: info.discount_months })
                  : t("codeHint", { percent: info.discount_percent })}
              </span>
            </div>
          )}
        </div>
      </section>

      <section aria-labelledby="aff-figures" className="flex flex-col gap-3">
        <h2 id="aff-figures" className="font-heading text-lg font-semibold text-ink">{t("results")}</h2>
        {[figures, money].map((row, i) => (
          <dl key={i} className="grid gap-3 sm:grid-cols-3">
            {row.map((f) => (
              <div key={f.key} className="rounded-lg border border-border bg-canvas p-4">
                <dt className="text-sm text-ink-muted">{f.label}</dt>
                <dd data-testid={`aff-${f.key}`} className="mt-1 font-heading text-2xl font-bold tabular-nums text-ink">{f.value}</dd>
                <dd className="mt-1 text-xs text-ink-muted">{f.hint}</dd>
              </div>
            ))}
          </dl>
        ))}
      </section>

      <section aria-labelledby="aff-payout" className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <h2 id="aff-payout" className="font-heading text-lg font-semibold text-ink">{t("payoutTitle")}</h2>
          {info.payout_mode === "auto" && info.connect === "active" && <Badge variant="secondary">{t("connectActive")}</Badge>}
        </div>
        {info.payout_mode === "manual" ? (
          <p className="text-sm text-ink-muted">{t("manualHint")}</p>
        ) : (
          <div className="flex flex-col items-start gap-3">
            <p className="text-sm text-ink-muted">
              {info.connect === "active" ? t("autoHint", { min: eur(info.auto_min_cents) })
                : info.connect === "pending" ? t("pendingConnect") : t("noConnect", { min: eur(info.auto_min_cents) })}
            </p>
            {info.connect !== "active" && info.connect !== "unknown" && (
              <Button disabled={busy} aria-busy={busy || undefined} onClick={() => connect()}>
                {info.connect === "pending" ? t("resumeConnect") : t("startConnect")}
              </Button>
            )}
            {info.connect === "active" && (
              <Button variant="outline" disabled={busy} aria-busy={busy || undefined} onClick={() => connect(openDashboard)}>
                {t("dashboard")}
              </Button>
            )}
            {info.connect === "unknown" && <p className="text-sm text-warning-ink">{t("errors.unavailable")}</p>}
          </div>
        )}
      </section>

      <section aria-labelledby="aff-commissions" className="flex flex-col gap-3">
        <h2 id="aff-commissions" className="font-heading text-lg font-semibold text-ink">{t("commissions")}</h2>
        {info.commissions.length === 0 ? <p className="text-sm text-ink-muted">{t("noCommission")}</p> : (
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="w-full text-sm">
              <thead className="bg-surface-raised text-left text-ink-muted">
                <tr><th className="px-3 py-2 font-medium">{t("date")}</th><th className="px-3 py-2 font-medium">{t("payment")}</th>
                  <th className="px-3 py-2 text-right font-medium">{t("commission")}</th><th className="px-3 py-2 font-medium">{t("state")}</th></tr>
              </thead>
              <tbody>
                {info.commissions.map((c) => (
                  <tr key={c.id} className="border-t border-border">
                    <td className="px-3 py-2 whitespace-nowrap text-ink">{date(c.date)}</td>
                    <td className="px-3 py-2 tabular-nums text-ink">{c.kind === "refund" ? t("refund") : eur(c.base_cents)}</td>
                    <td className="px-3 py-2 text-right tabular-nums text-ink">{eur(c.amount_cents)}</td>
                    <td className="px-3 py-2 text-ink-muted">
                      {c.paid ? t("statePaid") : new Date(c.available_at) > new Date() ? t("stateHold", { date: date(c.available_at) }) : t("stateDue")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {info.payouts.length > 0 && (
        <section aria-labelledby="aff-payouts" className="flex flex-col gap-3">
          <h2 id="aff-payouts" className="font-heading text-lg font-semibold text-ink">{t("payouts")}</h2>
          <ul className="flex flex-col divide-y divide-border rounded-lg border border-border">
            {info.payouts.map((p) => (
              <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
                <span className="text-ink">{date(p.date)}</span>
                <span className="text-ink-muted">{p.mode === "auto" ? t("payoutAuto") : t("payoutManual")}</span>
                <span className="font-medium tabular-nums text-ink">{eur(p.amount_cents)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
