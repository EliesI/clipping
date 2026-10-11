import type { LucideIcon } from "lucide-react";
// lucide-react n'a plus d'icônes de marques (Twitch) : MonitorPlay pour les rediffs
import { CreditCard, Film, HandCoins, HelpCircle, LayoutDashboard, Megaphone, MonitorPlay, Settings, Sparkles, Upload } from "lucide-react";

export type NavGroup = "main" | "account";
export interface NavItem {
  key: string; href: "/app" | "/app/clips" | "/app/subscription" | "/app/settings" | "/app/help" | "/app/changelog" | "/app/affiliation" | null;
  /** paramètres d'adresse (ex. onglet) : l'entrée mène à une vue d'une page, elle n'est jamais l'entrée active */
  query?: Record<string, string>;
  icon: LucideIcon; group: NavGroup; soon?: true;
  /** entrée montrée aux seuls affiliés (GET /me : `affiliate`) */
  affiliateOnly?: true;
}

export const NAV_ITEMS: NavItem[] = [
  { key: "dashboard", href: "/app", icon: LayoutDashboard, group: "main" },
  { key: "clips", href: "/app/clips", icon: Film, group: "main" },
  { key: "newVideo", href: "/app/clips", query: { ajouter: "1" }, icon: Upload, group: "main" },
  { key: "campaigns", href: null, icon: Megaphone, group: "main", soon: true },
  { key: "twitch", href: null, icon: MonitorPlay, group: "main", soon: true },
  { key: "billing", href: "/app/subscription", icon: CreditCard, group: "account" },
  { key: "affiliation", href: "/app/affiliation", icon: HandCoins, group: "account", affiliateOnly: true },
  { key: "settings", href: "/app/settings", icon: Settings, group: "account" },
  { key: "help", href: "/app/help", icon: HelpCircle, group: "account" },
  { key: "changelog", href: "/app/changelog", icon: Sparkles, group: "account" },
];

/** Cookie de la barre latérale (nom de shadcn) : « true » dépliée, « false » repliée ; écrit par SidebarProvider
 *  (components/ui/sidebar.tsx), lu par la mise en page serveur du backoffice pour `defaultOpen`. */
export const SIDEBAR_COOKIE = "sidebar_state";

export const NAV_GROUPS: NavGroup[] = ["main", "account"];

/** Entrée active pour un chemin interne sans langue (« /app/clips/12 » → clips). */
export function activeItem(path: string): NavItem | undefined {
  return [...NAV_ITEMS].filter((i) => i.href && !i.query && (path === i.href || path.startsWith(`${i.href}/`)))
    .sort((a, b) => (b.href?.length ?? 0) - (a.href?.length ?? 0))[0];
}
