"use client";
import { useEffect, useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { TooltipProvider } from "@/components/ui/tooltip";
import { usePathname } from "@/i18n/navigation";
import { SIDEBAR_COOKIE } from "@/lib/navigation";
import type { ThemeChoice } from "@/lib/theme";
import { cn } from "@/lib/utils";
import AppSidebar from "./AppSidebar";
import AppTopbar from "./AppTopbar";

/** Pages en plein écran (contenu sans largeur max ni marge) : l'éditeur. */
const FULL_BLEED = /\/edit\/?$/;

/** Cadre du backoffice : barre latérale fixe ≥ 1024 px (repliable), tiroir en dessous, en-tête, contenu ≤ 1280 px.
 *  `fullBleed` (par défaut : chemin de l'éditeur, …/edit) : le contenu occupe toute la zone, sans marge. */
export default function AppShell({ children, email, productName, theme, initialCollapsed, fullBleed }: {
  children: ReactNode; email: string; productName: string; theme: ThemeChoice; initialCollapsed: boolean;
  fullBleed?: boolean;
}) {
  const t = useTranslations("nav");
  // lu côté client : la mise en page n'est pas recalculée lors d'une navigation entre pages du backoffice
  const path = usePathname();
  const bleed = fullBleed ?? FULL_BLEED.test(path);
  const [collapsed, setCollapsed] = useState(initialCollapsed);
  const [drawer, setDrawer] = useState(false);

  // passage à ≥ 1024 px tiroir ouvert : on le ferme (la barre fixe prend le relais)
  useEffect(() => {
    const mq = window.matchMedia("(min-width: 1024px)");
    const close = () => { if (mq.matches) setDrawer(false); };
    mq.addEventListener?.("change", close);
    return () => mq.removeEventListener?.("change", close);
  }, []);

  function toggle() {
    const next = !collapsed;
    setCollapsed(next);
    document.cookie = `${SIDEBAR_COOKIE}=${next ? "collapsed" : "expanded"}; path=/; max-age=31536000; samesite=lax`;
  }

  return (
    <TooltipProvider>
      <div className="flex min-h-dvh">
        {/* la colonne s'étire sur toute la hauteur de la page (fond et bordure) ; son contenu reste collé en haut de la fenêtre */}
        <aside data-collapsed={collapsed}
          className={cn("hidden shrink-0 border-r border-border bg-surface transition-[width] lg:block",
            collapsed ? "w-[4.5rem]" : "w-64")}>
          <div className="sticky top-0 h-dvh">
            <AppSidebar productName={productName} collapsed={collapsed} onToggle={toggle} />
          </div>
        </aside>
        <div className="flex min-w-0 flex-1 flex-col">
          <AppTopbar email={email} theme={theme} onMenu={() => setDrawer(true)} />
          <main data-full-bleed={bleed || undefined}
            className={bleed ? "flex w-full min-w-0 flex-1 flex-col" : "mx-auto w-full max-w-screen-xl min-w-0 px-4 py-6 md:px-6"}>
            {children}
          </main>
        </div>
      </div>
      <Sheet open={drawer} onOpenChange={setDrawer}>
        <SheetContent side="left" closeLabel={t("closeMenu")} aria-describedby={undefined}
          // Radix écarte les liens du focus initial et tomberait sur une entrée « bientôt » (info-bulle ouverte) :
          // on place le focus sur l'entrée de la page courante
          onOpenAutoFocus={(e) => {
            e.preventDefault();
            const box = e.currentTarget as HTMLElement;
            (box.querySelector<HTMLElement>('[aria-current="page"]') ?? box.querySelector<HTMLElement>("nav a"))?.focus();
          }}
          className="w-72 max-w-[85vw] gap-0 p-0 lg:hidden">
          <SheetTitle className="sr-only">{t("menu")}</SheetTitle>
          <AppSidebar productName={productName} onNavigate={() => setDrawer(false)} />
        </SheetContent>
      </Sheet>
    </TooltipProvider>
  );
}
