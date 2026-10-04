"use client";
import { useTranslations } from "next-intl";
import { CheckCircle2, Loader2, XCircle } from "lucide-react";
import type { Lot } from "@/lib/progress";
import ProgressBar from "./ProgressBar";
import { etaMinutes } from "./eta";

/** Carte d'un lot en cours : « 3 clips prêts sur 10 · ≈ 4 min restantes », barre globale, une ligne par clip. */
export default function LotProgress({ lot }: { lot: Lot }) {
  const t = useTranslations("progress");
  const min = etaMinutes(lot.eta_s);
  const summary = t("lotSummary", { ready: lot.ready, total: lot.total });
  return (
    <article className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-4" aria-label={lot.title ?? summary}>
      <div className="flex flex-col gap-1">
        <p className="font-medium break-words text-ink">{lot.title ?? t("untitled")}</p>
        <p className="text-sm text-ink-muted">{summary} · {min === null ? t("etaSoon") : t("eta", { min })}</p>
      </div>
      <ProgressBar value={lot.total ? (100 * lot.ready) / lot.total : 0} label={summary} />
      <ul className="flex flex-col gap-1.5">
        {lot.clips.map((c) => (
          <li key={c.video_id} className="flex items-center gap-2 text-sm">
            {c.step === "ready" ? <CheckCircle2 aria-hidden="true" className="size-4 shrink-0 text-success-ink" />
              : c.step === "dropped" ? <XCircle aria-hidden="true" className="size-4 shrink-0 text-ink-muted" />
                : c.step === "queued" ? <span aria-hidden="true" className="size-4 shrink-0 rounded-full border border-border" />
                  : <Loader2 aria-hidden="true" className="size-4 shrink-0 animate-spin text-accent" />}
            <span className="text-ink">{t("clipN", { n: c.n })}</span>
            <span className="text-ink-muted">{c.pct === undefined ? t(`steps.${c.step}`) : t("withPct", { label: t(`steps.${c.step}`), pct: c.pct })}</span>
          </li>
        ))}
      </ul>
    </article>
  );
}
