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
import { type Identity as IdentityData, initials, shownName } from "@/lib/username";

/** Avatar (initiales du nom affiché, sinon du pseudo) et nom affiché (sinon @pseudo). En dessous : @pseudo quand un
 *  nom affiché existe ; l'e-mail en petit (tronqué, complet au survol) dans le menu, ou sans nom affiché. */
function Identity({ user, full = false }: { user: IdentityData; full?: boolean }) {
  const name = shownName(user);
  const handle = user.display_name ? `@${user.username}` : null;
  const showEmail = full || !handle;
  return (
    <>
      <Avatar className="size-8 rounded-lg">
        <AvatarFallback className="rounded-lg bg-accent-soft text-xs font-semibold text-accent-ink">{initials(user)}</AvatarFallback>
      </Avatar>
      <span className="grid min-w-0 flex-1 text-left text-sm leading-tight">
        <span className="truncate font-medium text-ink" title={name}>{name}</span>
        {handle && <span className="truncate text-xs text-ink-muted" title={handle}>{handle}</span>}
        {showEmail && <span className="truncate text-xs text-ink-muted" title={user.email}>{user.email}</span>}
      </span>
    </>
  );
}

/** Pied de la barre latérale (bloc sidebar-07) : compte courant et son menu (Paramètres, Aide, Se déconnecter). */
export default function NavUser({ user }: { user: IdentityData }) {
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
            <SidebarMenuButton size="lg" tooltip={shownName(user)}
              className="data-[state=open]:bg-sidebar-accent data-[state=open]:text-sidebar-accent-foreground">
              <Identity user={user} />
              <ChevronsUpDown className="ml-auto size-4 text-ink-faint" aria-hidden="true" />
            </SidebarMenuButton>
          </DropdownMenuTrigger>
          <DropdownMenuContent side={isMobile ? "bottom" : "right"} align="end" sideOffset={4}
            className="w-(--radix-dropdown-menu-trigger-width) max-w-[calc(100vw-2rem)] min-w-56 rounded-lg">
            <DropdownMenuLabel className="p-0 font-normal">
              <span className="flex items-center gap-2 px-1 py-1.5"><Identity user={user} full /></span>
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
