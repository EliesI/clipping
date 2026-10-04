"use client";
import { Coins } from "lucide-react";
import { useTranslations } from "next-intl";
import { buttonVariants } from "@/components/ui/button";
import { SidebarMenu, SidebarMenuButton, SidebarMenuItem, useSidebar } from "@/components/ui/sidebar";
import { Link } from "@/i18n/navigation";
import type { Balance } from "@/lib/billing";
import { cn } from "@/lib/utils";

/** 12000 → « 3 h 20 » ; 1800 → « 30 min ». */
function hours(s: number): string {
  const m = Math.floor(s / 60), h = Math.floor(m / 60);
  return h ? `${h} h${m % 60 ? ` ${String(m % 60).padStart(2, "0")}` : ""}` : `${m} min`;
}

/** Sous cette part du quota, la barre passe en avertissement. */
const LOW_RATIO = 0.1;

/** Compteur de crédits : « CRÉDITS », restants du mois / quota en gras, « +packs » en accent, barre de progression
 *  et bouton vers les packs (ou les formules sans abonnement). Replié : icône et info-bulle « 432/600 +500 ».
 *  Le bloc entier mène à la page Abonnement. */
export default function CreditsMeter({ balance }: { balance: Balance }) {
  const t = useTranslations("billing.sidebar");
  const { setOpenMobile, state, isMobile } = useSidebar();
  const quota = balance.quota ?? 0;
  const unlimited = balance.unlimited;
  const metered = !unlimited && quota > 0;
  const left = Math.min(balance.monthly, quota);
  const low = metered && left < quota * LOW_RATIO;
  const showPacks = !unlimited && balance.pack > 0;
  const figure = unlimited ? t("unlimited") : metered ? `${balance.monthly}/${quota}` : String(balance.total);
  const tip = [figure, showPacks && metered ? `+${balance.pack}` : ""].filter(Boolean).join(" ");
  // nom accessible = texte visible (« Crédits 432/600 +500 »)
  const name = `${t("title")} ${figure}${showPacks && metered ? ` +${balance.pack}` : ""}`;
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
    <>
      <div className="flex flex-col gap-2 rounded-lg border border-border bg-canvas p-3">
        <Link href="/app/subscription" aria-label={name} onClick={close}
          className="flex min-h-10 flex-col justify-center gap-2 rounded-sm md:min-h-0">
          <span className="flex items-baseline justify-between gap-2">
            <span className="text-[11px] font-medium tracking-wider text-ink-muted uppercase">{t("title")}</span>
            <span className="flex items-baseline gap-1.5 tabular-nums">
              <span className="text-sm font-bold text-ink">{figure}</span>
              {showPacks && <span className="text-xs font-semibold text-accent-ink">{`+${balance.pack}`}</span>}
            </span>
          </span>
          {metered && (
            <span role="progressbar" aria-label={t("bar")} aria-valuemin={0} aria-valuemax={quota} aria-valuenow={left}
              aria-valuetext={t("monthLeft", { left: balance.monthly, quota })} data-low={low || undefined}
              className="block h-1.5 w-full overflow-hidden rounded-full bg-surface-raised">
              <span className={cn("block h-full rounded-full", low ? "bg-warning-ink" : "bg-accent")}
                style={{ width: `${Math.round((left / quota) * 100)}%` }} />
            </span>
          )}
          {metered && balance.preanalysis_left_s != null && (
            <span className="text-xs text-ink-muted tabular-nums">{t("search", { left: hours(balance.preanalysis_left_s) })}</span>
          )}
        </Link>
        {!unlimited && (
          <Link href={{ pathname: "/app/subscription", hash: metered ? "packs" : "plans" }} onClick={close}
            className={cn(buttonVariants({ variant: "outline", size: "md" }), "w-full border-accent/40 bg-accent-soft px-3 py-1 text-xs font-medium text-accent-ink hover:bg-accent-soft md:min-h-8")}>
            {t(metered ? "buy" : "choose")}
          </Link>
        )}
      </div>
    </>
  );
}
