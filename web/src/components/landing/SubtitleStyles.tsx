"use client";
// Sélecteur de styles de sous-titres (carte « Sous-titres animés ») : trois styles réels de Clipy, avec un exemple.
import { useState } from "react";
import { useTranslations } from "next-intl";
import { cn } from "@/lib/utils";

const STYLES = ["bold", "highlight", "minimal"] as const;

export default function SubtitleStyles() {
  const t = useTranslations("landing.features.mock.styles");
  const [style, setStyle] = useState<(typeof STYLES)[number]>("bold");
  return (
    <div className="flex h-full flex-col gap-3">
      <div role="tablist" aria-label={t("label")} className="flex gap-1 rounded-full bg-surface-raised p-1">
        {STYLES.map((s) => (
          <button key={s} type="button" role="tab" aria-selected={style === s} onClick={() => setStyle(s)}
            className={cn("min-h-9 flex-1 rounded-full px-2 text-xs font-semibold transition",
              style === s ? "bg-accent text-white" : "text-ink-muted hover:text-ink")}>{t(`${s}.name`)}</button>
        ))}
      </div>
      <div role="tabpanel" className="grid flex-1 place-items-center rounded-md bg-night px-3 py-6 text-center text-night-ink">
        {style === "bold" && (
          <p className="font-heading text-xl font-black tracking-tight uppercase [text-shadow:0_2px_0_var(--night)]">
            {t("bold.before")} <span className="text-night-accent">{t("bold.word")}</span> {t("bold.after")}
          </p>
        )}
        {style === "highlight" && (
          <p className="font-heading text-xl font-extrabold uppercase">
            {t("highlight.before")} <span className="rounded bg-accent px-1.5 text-white">{t("highlight.word")}</span>
          </p>
        )}
        {style === "minimal" && <p className="text-base font-medium">{t("minimal.text")}</p>}
      </div>
    </div>
  );
}
