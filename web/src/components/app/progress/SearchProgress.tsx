"use client";
import { useTranslations } from "next-intl";
import { Loader2 } from "lucide-react";
import type { Search } from "@/lib/progress";
import ProgressBar from "./ProgressBar";
import { etaMinutes } from "./eta";

/** Recherche des moments en cours : temps restant estimé et barre (plafonnée à 95 % par le serveur). */
export default function SearchProgress({ search }: { search: Search }) {
  const t = useTranslations("progress");
  const min = etaMinutes(search.eta_s);
  return (
    <div role="status" className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-4">
      <div className="flex items-start gap-3">
        <Loader2 aria-hidden="true" className="mt-0.5 size-5 shrink-0 animate-spin text-accent" />
        <div className="flex flex-col gap-1">
          <p className="font-medium text-ink">{t("searching")}</p>
          {search.sub_step && (
            <p className="text-sm text-ink">{search.sub_pct ? t("withPct", { label: t(`sub.${search.sub_step}`), pct: search.sub_pct })
              : t(`sub.${search.sub_step}`)}</p>
          )}
          <p className="text-sm text-ink-muted">{min === null ? t("etaSoon") : t("eta", { min })}</p>
        </div>
      </div>
      <ProgressBar value={search.pct} label={t("searching")} />
    </div>
  );
}
