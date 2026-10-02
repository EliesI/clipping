"use client";
import type { ReactNode } from "react";
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar";
import { usePathname } from "@/i18n/navigation";
import type { ThemeChoice } from "@/lib/theme";
import type { Identity } from "@/lib/username";
import AppSidebar from "./AppSidebar";
import AppTopbar from "./AppTopbar";

/** Pages en plein écran (contenu sans largeur max ni marge) : l'éditeur. */
const FULL_BLEED = /\/edit\/?$/;

/** Cadre du backoffice (bloc shadcn sidebar-07) : barre latérale repliable en icônes (Ctrl/Cmd+B, état dans le
 *  cookie sidebar_state lu côté serveur pour `defaultOpen`), tiroir sous 768 px, en-tête, contenu ≤ 1280 px.
 *  `fullBleed` (par défaut : chemin de l'éditeur, …/edit) : le contenu occupe toute la zone, sans marge. */
export default function AppShell({ children, user, theme, defaultOpen, fullBleed }: {
  children: ReactNode; user: Identity; theme: ThemeChoice; defaultOpen: boolean; fullBleed?: boolean;
}) {
  // lu côté client : la mise en page n'est pas recalculée lors d'une navigation entre pages du backoffice
  const path = usePathname();
  const bleed = fullBleed ?? FULL_BLEED.test(path);
  return (
    <SidebarProvider defaultOpen={defaultOpen}>
      <AppSidebar user={user} />
      <SidebarInset>
        <AppTopbar theme={theme} />
        <main data-full-bleed={bleed || undefined}
          className={bleed ? "flex w-full min-w-0 flex-1 flex-col"
            : "@container/main mx-auto w-full max-w-screen-xl min-w-0 px-4 py-6 md:px-6 lg:py-8"}>
          {children}
        </main>
      </SidebarInset>
    </SidebarProvider>
  );
}
