"use client";
import { Coins } from "lucide-react";
import { useTranslations } from "next-intl";
import { buttonVariants } from "@/components/ui/button";
import { SidebarMenu, SidebarMenuButton, SidebarMenuItem, useSidebar } from "@/components/ui/sidebar";
import { Link } from "@/i18n/navigation";
import { type Balance, hoursLabel, type Pot } from "@/lib/billing";
import { cn } from "@/lib/utils";

/** Sous cette part du quota, la barre passe en avertissement. */
const LOW_RATIO = 0.1;

/** Une ligne du compteur : libellé, restant du mois / quota en gras, « +packs » en accent, barre de progression. */
function Row({ label, bar, pot, fmt, valueText }: {
  label: string; bar: string; pot: Pot; fmt: (n: number) => string; valueText: string;
}) {
  const metered = pot.quota > 0;
  const left = Math.min(pot.monthly, pot.quota);
  const low = metered && left < pot.quota * LOW_RATIO;
  return (
    <span className="flex flex-col gap-1.5">
      <span className="flex items-baseline justify-between gap-2">
        <span className="text-[11px] font-medium tracking-wider text-ink-muted uppercase">{label}</span>
        <span className="flex items-baseline gap-1.5 tabular-nums">
          <span className="text-sm font-bold text-ink">{metered ? `${fmt(pot.monthly)}/${fmt(pot.quota)}` : fmt(pot.total)}</span>
          {metered && pot.pack > 0 && <span className="text-xs font-semibold text-accent-ink">{`+${fmt(pot.pack)}`}</span>}
        </span>
      </span>
      {metered && (
        <span role="progressbar" aria-label={bar} aria-valuemin={0} aria-valuemax={pot.quota} aria-valuenow={left}
          aria-valuetext={valueText} data-low={low || undefined}
          className="block h-1.5 w-full overflow-hidden rounded-full bg-surface-raised">
          <span className={cn("block h-full rounded-full", low ? "bg-warning-ink" : "bg-accent")}
            style={{ width: `${Math.round((left / pot.quota) * 100)}%` }} />
        </span>
      )}
    </span>
  );
}

/** Compteur des soldes : heures de rediff (minutes d'analyse) et clips, chacun avec restants du mois / quota en
 *  gras, « +packs » en accent et sa barre ; bouton vers les packs (ou les formules sans abonnement). Replié : icône
 *  et info-bulle « 6 h 40 · 52 clips ». Le bloc entier mène à la page Abonnement. */
export default function CreditsMeter({ balance }: { balance: Balance }) {
  const t = useTranslations("billing.sidebar");
  const { setOpenMobile, state, isMobile } = useSidebar();
  const { unlimited, clips, minutes } = balance;
  const metered = !unlimited && (clips.quota > 0 || minutes.quota > 0);
  // résumé (info-bulle et nom accessible) : total disponible de chaque solde, packs compris
  const tip = unlimited ? t("unlimited") : t("summary", { hours: hoursLabel(minutes.total), clips: clips.total });
  const name = `${t("title")} ${tip}`;
  const close = () => setOpenMobile(false);
  // replié (≥ 768 px) : icône seule, infobulle ; dans le tiroir mobile, toujours le bloc complet
  if (state === "collapsed" && !isMobile) {
    return (
      <SidebarMenu>
        <SidebarMenuItem>
          <SidebarMenuButton asChild tooltip={tip} className="text-ink-muted hover:text-ink">
            <Link href="/app/subscription" aria-label={name} onClick={close}>
              <Coins aria-hidden="true" />
              <span>{tip}</span>
            </Link>
          </SidebarMenuButton>
        </SidebarMenuItem>
      </SidebarMenu>
    );
  }
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border bg-canvas p-3">
      <Link href="/app/subscription" aria-label={name} onClick={close}
        className="flex min-h-10 flex-col justify-center gap-2.5 rounded-sm md:min-h-0">
        {unlimited ? (
          <span className="flex items-baseline justify-between gap-2">
            <span className="text-[11px] font-medium tracking-wider text-ink-muted uppercase">{t("title")}</span>
            <span className="text-sm font-bold text-ink">{t("unlimited")}</span>
          </span>
        ) : (
          <>
            <Row label={t("hours")} bar={t("hoursBar")} pot={minutes} fmt={hoursLabel}
              valueText={t("hoursLeft", { left: hoursLabel(minutes.monthly), quota: hoursLabel(minutes.quota) })} />
            <Row label={t("clips")} bar={t("clipsBar")} pot={clips} fmt={String}
              valueText={t("clipsLeft", { left: clips.monthly, quota: clips.quota })} />
          </>
        )}
      </Link>
      {!unlimited && (
        <Link href={{ pathname: "/app/subscription", hash: metered ? "packs" : "plans" }} onClick={close}
          className={cn(buttonVariants({ variant: "outline", size: "md" }), "w-full border-accent/40 bg-accent-soft px-3 py-1 text-xs font-medium text-accent-ink hover:bg-accent-soft md:min-h-8")}>
          {t(metered ? "buy" : "choose")}
        </Link>
      )}
    </div>
  );
}
