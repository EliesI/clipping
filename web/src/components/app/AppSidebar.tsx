"use client";
import { useState } from "react";
import { useTranslations } from "next-intl";
import { Infinity as InfinityIcon, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { Link, usePathname } from "@/i18n/navigation";
import { activeItem, NAV_GROUPS, NAV_ITEMS, type NavItem } from "@/lib/navigation";
import { cn } from "@/lib/utils";
import Logo from "./Logo";

interface Props {
  productName: string;
  /** Repliée en icônes (ordinateur). */
  collapsed?: boolean;
  /** Présent : bouton de repli affiché (barre fixe ≥ 1024 px). */
  onToggle?: () => void;
  /** Présent : rendu dans le tiroir mobile, appelé quand on suit un lien. */
  onNavigate?: () => void;
}

const ITEM = "flex min-h-10 w-full min-w-0 items-center gap-3 rounded-md px-3 py-2 text-sm font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-focus";

/** Entrée pas encore disponible : pas un lien ; info-bulle « Arrive bientôt » au survol, au focus et au toucher. */
function SoonItem({ item, label, collapsed }: { item: NavItem; label: string; collapsed: boolean }) {
  const t = useTranslations("nav");
  const [open, setOpen] = useState(false);
  const Icon = item.icon;
  return (
    <Tooltip open={open} onOpenChange={setOpen}>
      <TooltipTrigger asChild>
        <span aria-disabled="true" tabIndex={0} onClick={() => setOpen(true)}
          className={cn(ITEM, "cursor-not-allowed text-ink-faint", collapsed && "justify-center px-0")}>
          <Icon className="size-4 shrink-0" aria-hidden="true" />
          <span className={cn("min-w-0 flex-1 leading-snug break-words", collapsed && "sr-only")}>{label}</span>
          <Badge variant="secondary" className={cn("text-ink-muted", collapsed && "sr-only")}>{t("soon")}</Badge>
        </span>
      </TooltipTrigger>
      <TooltipContent side="right">{t("soonHint")}</TooltipContent>
    </Tooltip>
  );
}

function LinkItem({ item, label, active, collapsed, onNavigate }: {
  item: NavItem & { href: NonNullable<NavItem["href"]> }; label: string; active: boolean; collapsed: boolean;
  onNavigate?: () => void;
}) {
  const Icon = item.icon;
  const link = (
    <Link href={item.href} aria-current={active ? "page" : undefined} onClick={onNavigate}
      className={cn(ITEM, collapsed && "justify-center px-0",
        active ? "bg-accent-soft text-accent-ink" : "text-ink-muted hover:bg-surface-raised hover:text-ink")}>
      <Icon className="size-4 shrink-0" aria-hidden="true" />
      <span className={cn("min-w-0 flex-1 leading-snug break-words", collapsed && "sr-only")}>{label}</span>
    </Link>
  );
  if (!collapsed) return link;
  return (
    <Tooltip>
      <TooltipTrigger asChild>{link}</TooltipTrigger>
      <TooltipContent side="right">{label}</TooltipContent>
    </Tooltip>
  );
}

/** Barre latérale générée depuis NAV_ITEMS (barre fixe ou contenu du tiroir mobile). */
export default function AppSidebar({ productName, collapsed = false, onToggle, onNavigate }: Props) {
  const t = useTranslations("nav");
  const active = activeItem(usePathname());
  return (
    <div className="flex h-full min-h-0 flex-col gap-4 p-3">
      <div className={cn("flex min-h-10 items-center gap-2", collapsed ? "flex-col" : "justify-between")}>
        <Link href="/app" onClick={onNavigate} aria-label={collapsed ? productName : undefined}
          className="min-w-0 rounded-md px-1 outline-none focus-visible:ring-2 focus-visible:ring-focus">
          <Logo name={productName} compact={collapsed} />
        </Link>
        {onToggle && (
          <Button variant="ghost" size="icon" onClick={onToggle} aria-label={collapsed ? t("expand") : t("collapse")}
            aria-expanded={!collapsed}>
            {collapsed ? <PanelLeftOpen aria-hidden="true" /> : <PanelLeftClose aria-hidden="true" />}
          </Button>
        )}
      </div>
      <nav aria-label={t("label")} className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto">
        {NAV_GROUPS.map((g) => (
          <div key={g} className="flex flex-col gap-1">
            <p className={cn("px-3 pb-1 text-xs font-semibold tracking-wide text-ink-faint uppercase", collapsed && "sr-only")}>
              {t(`groups.${g}`)}
            </p>
            <ul className="flex flex-col gap-1">
              {NAV_ITEMS.filter((i) => i.group === g).map((i) => {
                // clés vérifiées par navigation.test.ts (nav.<key> dans les deux langues)
                const label = t(i.key as "dashboard");
                return (
                  <li key={i.key}>
                    {i.href === null
                      ? <SoonItem item={i} label={label} collapsed={collapsed} />
                      : <LinkItem item={{ ...i, href: i.href }} label={label} active={active?.key === i.key}
                          collapsed={collapsed} onNavigate={onNavigate} />}
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>
      <div className={cn("flex items-center gap-3 rounded-lg border border-border bg-surface-raised p-3",
        collapsed && "justify-center p-2")}>
        <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent-ink">
          <InfinityIcon className="size-4" aria-hidden="true" />
        </span>
        <div className={cn("min-w-0", collapsed && "sr-only")}>
          <p className="text-sm font-semibold text-ink">{t("credits")}</p>
          <p className="text-xs text-ink-muted">{t("creditsBeta")}</p>
        </div>
      </div>
    </div>
  );
}
