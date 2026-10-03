"use client";
import { useState } from "react";
import { Coins } from "lucide-react";
import { useTranslations } from "next-intl";
import { BRAND } from "@/config/brand";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupLabel, SidebarHeader, SidebarMenu,
  SidebarMenuBadge, SidebarMenuButton, SidebarMenuItem, SidebarRail, useSidebar,
} from "@/components/ui/sidebar";
import { Link, usePathname } from "@/i18n/navigation";
import { activeItem, NAV_GROUPS, NAV_ITEMS, type NavItem } from "@/lib/navigation";
import type { Balance } from "@/lib/billing";
import type { Identity } from "@/lib/username";
import Logo from "./Logo";
import NavUser from "./NavUser";

/** Entrée pas encore disponible : pas un lien (aria-disabled), badge « Bientôt », info-bulle « Libellé · Arrive bientôt »
 *  au survol, au focus et au toucher, que la barre soit dépliée ou repliée. */
function SoonItem({ item, label }: { item: NavItem; label: string }) {
  const t = useTranslations("nav");
  const [open, setOpen] = useState(false);
  const Icon = item.icon;
  return (
    <SidebarMenuItem>
      <Tooltip open={open} onOpenChange={setOpen}>
        <TooltipTrigger asChild>
          <SidebarMenuButton aria-disabled="true" onClick={() => setOpen(true)}
            className="cursor-not-allowed pr-14 text-ink-faint hover:bg-transparent hover:text-ink-faint aria-disabled:pointer-events-auto aria-disabled:opacity-100">
            <Icon aria-hidden="true" />
            <span>{label}</span>
          </SidebarMenuButton>
        </TooltipTrigger>
        {/* libellé toujours rappelé : replié il n'est plus visible, déplié il peut être tronqué */}
        <TooltipContent side="right">{`${label} · ${t("soonHint")}`}</TooltipContent>
      </Tooltip>
      <SidebarMenuBadge className="rounded-full bg-surface-raised px-1.5 text-[11px] font-medium text-ink-muted">{t("soon")}</SidebarMenuBadge>
    </SidebarMenuItem>
  );
}

function LinkItem({ item, href, label, active }: {
  item: NavItem; href: NonNullable<NavItem["href"]>; label: string; active: boolean;
}) {
  const { setOpenMobile } = useSidebar();
  const Icon = item.icon;
  return (
    <SidebarMenuItem>
      <SidebarMenuButton asChild isActive={active} tooltip={label}
        className="text-ink-muted hover:text-ink data-[active=true]:text-ink">
        <Link href={item.query ? { pathname: href, query: item.query } : href} aria-current={active ? "page" : undefined} onClick={() => setOpenMobile(false)}>
          <Icon aria-hidden="true" />
          <span>{label}</span>
        </Link>
      </SidebarMenuButton>
    </SidebarMenuItem>
  );
}

/** Solde de crédits, toujours visible (icône seule quand la barre est repliée), lien vers la facturation. */
function CreditsItem({ balance }: { balance: Balance }) {
  const t = useTranslations("billing.sidebar");
  const { setOpenMobile } = useSidebar();
  const label = balance.unlimited ? t("unlimited") : t("credits", { count: balance.total });
  return (
    <SidebarMenu>
      <SidebarMenuItem>
        <SidebarMenuButton asChild tooltip={label} className="text-ink-muted hover:text-ink">
          <Link href={{ pathname: "/app/settings", query: { onglet: "billing" } }} aria-label={t("label", { balance: label })}
            onClick={() => setOpenMobile(false)}>
            <Coins aria-hidden="true" />
            <span className="tabular-nums">{label}</span>
          </Link>
        </SidebarMenuButton>
      </SidebarMenuItem>
    </SidebarMenu>
  );
}

/** Barre latérale du backoffice (bloc shadcn sidebar-07) : marque, groupes générés depuis NAV_ITEMS, compte en pied.
 *  Repliable en icônes (≥ 768 px), tiroir en dessous. */
export default function AppSidebar({ user, balance = null }: { user: Identity; balance?: Balance | null }) {
  const t = useTranslations("nav");
  const { setOpenMobile } = useSidebar();
  const active = activeItem(usePathname());
  return (
    <Sidebar collapsible="icon" mobileLabels={{ title: t("menu"), close: t("closeMenu") }}>
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton asChild size="lg" tooltip={BRAND.name} className="hover:bg-transparent">
              <Link href="/app" aria-label={BRAND.name} onClick={() => setOpenMobile(false)}>
                {/* replié : l'initiale dans un carré (même gabarit que les icônes des entrées) */}
                <span className="hidden size-8 shrink-0 items-center justify-center group-data-[collapsible=icon]:flex">
                  <Logo compact className="text-lg" />
                </span>
                <span className="px-1 group-data-[collapsible=icon]:hidden"><Logo className="text-xl" /></span>
              </Link>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        <nav aria-label={t("label")}>
          {NAV_GROUPS.map((g) => (
            <SidebarGroup key={g}>
              <SidebarGroupLabel>{t(`groups.${g}`)}</SidebarGroupLabel>
              <SidebarMenu>
                {NAV_ITEMS.filter((i) => i.group === g).map((i) => {
                  // clés vérifiées par navigation.test.ts (nav.<key> dans les deux langues)
                  const label = t(i.key as "dashboard");
                  return i.href === null
                    ? <SoonItem key={i.key} item={i} label={label} />
                    : <LinkItem key={i.key} item={i} href={i.href} label={label} active={active?.key === i.key} />;
                })}
              </SidebarMenu>
            </SidebarGroup>
          ))}
        </nav>
      </SidebarContent>
      <SidebarFooter>
        {balance && <CreditsItem balance={balance} />}
        <NavUser user={user} />
      </SidebarFooter>
      <SidebarRail label={t("toggleSidebar")} />
    </Sidebar>
  );
}
