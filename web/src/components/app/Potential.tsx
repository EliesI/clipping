"use client";
// Potentiel d'un moment ou d'un clip (0–100, notation par type de vidéo) et ses badges : critères les plus forts de la
// grille, sujet sensible. Couleur : vert à partir de 75 (pré-coché), violet de 50 à 74, discret en dessous.
import { useTranslations } from "next-intl";
import { cn } from "@/lib/utils";

export function potentialTone(value: number): string {
  return value >= 75 ? "text-success-ink" : value >= 50 ? "text-accent-ink" : "text-ink-muted";
}

export default function Potential({ value, badges = [], sensitive = false, className }: {
  value: number; badges?: string[]; sensitive?: boolean; className?: string;
}) {
  const t = useTranslations("scoring");
  const label = (b: string) => (t.has(`badges.${b}` as "badges.hook") ? t(`badges.${b}` as "badges.hook") : b);
  return (
    <span className={cn("flex flex-wrap items-center gap-1.5", className)}>
      <span className={cn("font-heading text-base font-bold tabular-nums", potentialTone(value))}
        aria-label={`${t("potential")} ${t("outOf", { value })}`}>
        {value}<span className="text-xs font-medium text-ink-faint">/100</span>
      </span>
      {badges.map((b) => (
        <span key={b} className="rounded-full bg-accent-soft px-2 py-0.5 text-xs font-medium text-accent-ink">{label(b)}</span>
      ))}
      {sensitive && <span className="rounded-full bg-warning px-2 py-0.5 text-xs font-medium text-warning-ink">{t("sensitive")}</span>}
    </span>
  );
}
