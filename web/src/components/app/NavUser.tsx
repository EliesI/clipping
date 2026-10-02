"use client";
import { useLocale, useTranslations } from "next-intl";
import { ChevronsUpDown, HelpCircle, LogOut, Settings } from "lucide-react";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { SidebarMenu, SidebarMenuButton, SidebarMenuItem, useSidebar } from "@/components/ui/sidebar";
import { Link } from "@/i18n/navigation";
import { BACKEND, navigation } from "@/lib/api";

/** « jean.dupont@ex.fr » → « JD » ; « elies@ex.fr » → « EL ». */
export function initials(email: string): string {
  const local = email.split("@")[0] ?? "";
  const parts = local.split(/[._+-]+/).filter(Boolean);
  const s = parts.length >= 2 ? parts[0][0] + parts[1][0] : local.slice(0, 2);
  return s.toUpperCase();
}

function Identity({ email, plan }: { email: string; plan: string }) {
  return (
    <>
      <Avatar className="size-8 rounded-lg">
        <AvatarFallback className="rounded-lg bg-accent-soft text-xs font-semibold text-accent-ink">{initials(email)}</AvatarFallback>
      </Avatar>
      <span className="grid min-w-0 flex-1 text-left text-sm leading-tight">
        <span className="truncate font-medium text-ink" title={email}>{email}</span>
        <span className="truncate text-xs text-ink-muted">{plan}</span>
      </span>
    </>
  );
}

/** Pied de la barre latérale (bloc sidebar-07) : compte courant et son menu (Paramètres, Aide, Se déconnecter). */
export default function NavUser({ email }: { email: string }) {
  const t = useTranslations("nav");
  const locale = useLocale();
  const { isMobile, setOpenMobile } = useSidebar();
  async function logout() {
    await fetch(`${BACKEND}/auth/logout`, { method: "POST" }).catch(() => undefined);
    navigation.go(`/${locale}`);
  }
  return (
    <SidebarMenu>
      <SidebarMenuItem>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <SidebarMenuButton size="lg" tooltip={email}
              className="data-[state=open]:bg-sidebar-accent data-[state=open]:text-sidebar-accent-foreground">
              <Identity email={email} plan={t("plan")} />
              <ChevronsUpDown className="ml-auto size-4 text-ink-faint" aria-hidden="true" />
            </SidebarMenuButton>
          </DropdownMenuTrigger>
          <DropdownMenuContent side={isMobile ? "bottom" : "right"} align="end" sideOffset={4}
            className="w-(--radix-dropdown-menu-trigger-width) max-w-[calc(100vw-2rem)] min-w-56 rounded-lg">
            <DropdownMenuLabel className="p-0 font-normal">
              <span className="flex items-center gap-2 px-1 py-1.5"><Identity email={email} plan={t("plan")} /></span>
            </DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuGroup>
              <DropdownMenuItem asChild className="min-h-10">
                <Link href="/app/settings" onClick={() => setOpenMobile(false)}><Settings aria-hidden="true" />{t("settings")}</Link>
              </DropdownMenuItem>
              <DropdownMenuItem asChild className="min-h-10">
                <Link href="/app/help" onClick={() => setOpenMobile(false)}><HelpCircle aria-hidden="true" />{t("help")}</Link>
              </DropdownMenuItem>
            </DropdownMenuGroup>
            <DropdownMenuSeparator />
            <DropdownMenuItem className="min-h-10" onSelect={() => { void logout(); }}>
              <LogOut aria-hidden="true" />{t("logout")}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </SidebarMenuItem>
    </SidebarMenu>
  );
}
