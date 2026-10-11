"use client";
import { Fragment } from "react";
import { useTranslations } from "next-intl";
import { useParams } from "next/navigation";
import {
  Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator,
} from "@/components/ui/breadcrumb";
import { Separator } from "@/components/ui/separator";
import { SidebarTrigger } from "@/components/ui/sidebar";
import { Link, usePathname } from "@/i18n/navigation";
import { activeItem } from "@/lib/navigation";
import type { ThemeChoice } from "@/lib/theme";
import ThemeToggle from "./ThemeToggle";

type Href = "/app" | "/app/clips" | "/app/subscription" | "/app/settings" | "/app/help" | "/app/changelog" | "/app/affiliation" | { pathname: "/app/clips/[id]"; params: { id: string } };
export interface Crumb { label: string; href?: Href }

/** Fil d'Ariane : accueil du backoffice → section → page (la dernière étape n'est pas un lien). */
export function useCrumbs(): Crumb[] {
  const t = useTranslations("nav");
  const path = usePathname();
  const { id } = useParams<{ id?: string }>();
  const crumbs: Crumb[] = [{ label: t("dashboard"), href: "/app" }];
  const section = activeItem(path);
  if (section?.href && section.href !== "/app") crumbs.push({ label: t(section.key as "dashboard"), href: section.href });
  if (section?.key === "clips" && id) crumbs.push({ label: t("clipCrumb", { id }), href: { pathname: "/app/clips/[id]", params: { id } } });
  if (section?.key === "clips" && id && /\/edit\/?$/.test(path)) crumbs.push({ label: t("editorCrumb") });
  delete crumbs[crumbs.length - 1].href;
  return crumbs;
}

/** En-tête de la zone de contenu (bloc sidebar-07) : repli de la barre, fil d'Ariane, thème. La langue se change
 *  dans Paramètres > Profil. Hauteur 4 rem : l'éditeur plein écran s'y cale (editor.css). */
export default function AppTopbar({ theme }: { theme: ThemeChoice }) {
  const t = useTranslations("nav");
  const tc = useTranslations("common");
  const crumbs = useCrumbs();
  return (
    <header className="sticky top-0 z-30 flex h-16 shrink-0 items-center gap-2 border-b border-border bg-canvas/90 px-4 backdrop-blur md:px-6">
      <SidebarTrigger label={t("toggleSidebar")} className="-ml-1" />
      <Separator orientation="vertical" className="mr-1 data-[orientation=vertical]:h-4" />
      <Breadcrumb label={t("breadcrumb")} className="min-w-0 flex-1">
        <BreadcrumbList className="flex-nowrap">
          {crumbs.map((c, i) => {
            const last = i === crumbs.length - 1;
            // < 640 px : seule la page courante est affichée
            return (
              <Fragment key={c.label}>
                <BreadcrumbItem className={last ? "min-w-0" : "hidden shrink-0 sm:inline-flex"}>
                  {c.href
                    ? <BreadcrumbLink asChild><Link href={c.href}>{c.label}</Link></BreadcrumbLink>
                    : <BreadcrumbPage className="truncate" title={c.label}>{c.label}</BreadcrumbPage>}
                </BreadcrumbItem>
                {!last && <BreadcrumbSeparator className="hidden sm:inline-flex" />}
              </Fragment>
            );
          })}
        </BreadcrumbList>
      </Breadcrumb>
      <ThemeToggle initial={theme} labels={{ trigger: tc("theme"), light: tc("themeLight"), dark: tc("themeDark"), system: tc("themeSystem") }} />
    </header>
  );
}
