"use client";
// Agencement de l'éditeur selon la largeur (spec §6) :
// - ≥ 768 px : aperçu | panneaux, barre de rendu sous les panneaux, timeline en bas ; l'éditeur occupe la hauteur
//   de la fenêtre. Les trois panneaux sont côte à côte si leur zone mesure au moins 42 rem, sinon en onglets
//   (seuil sur la largeur réelle de la zone : la barre latérale dépliée la réduit) ;
// - < 768 px : aperçu en haut (≤ 55 dvh), panneaux en onglets (seul l'actif est rendu), timeline, puis barre de
//   rendu collée en bas de l'écran ; la page défile verticalement, la timeline horizontalement dans son cadre.
import { useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import "./editor.css";

export type PanelId = "inspector" | "style" | "add";
export interface PanelDef { id: PanelId; label: string; content: ReactNode }

const WIDE = "(min-width: 768px)";
/** Largeur minimale (px) de la zone des panneaux pour les montrer côte à côte (3 × 14 rem). */
export const COLUMNS_MIN = 672;

function subscribe(onChange: () => void) {
  const mq = window.matchMedia(WIDE);
  mq.addEventListener?.("change", onChange);
  return () => mq.removeEventListener?.("change", onChange);
}

/** Largeur mesurée d'un élément (0 tant qu'il n'est pas mis en page), suivie au redimensionnement. */
function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const read = () => setWidth(el.getBoundingClientRect().width);
    read();
    const ro = new ResizeObserver(read);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, width] as const;
}

/** Vrai à partir de 768 px (rendu serveur : agencement large). */
export function useWide(): boolean {
  return useSyncExternalStore(subscribe, () => window.matchMedia(WIDE).matches, () => true);
}

export default function EditorLayout({ header, preview, panels, renderBar, timeline, tab, onTab }: {
  header?: ReactNode; preview: ReactNode; panels: PanelDef[]; renderBar?: ReactNode; timeline: ReactNode;
  /** Onglet actif sous 768 px (une sélection dans la timeline ramène à l'inspecteur). */
  tab: PanelId; onTab: (tab: PanelId) => void;
}) {
  const t = useTranslations("editor");
  const wide = useWide();
  const [sideRef, sideWidth] = useWidth<HTMLDivElement>();
  // largeur pas encore connue (0) : colonnes ; elle est lue avant l'affichage (useLayoutEffect)
  const columns = wide && !(sideWidth > 0 && sideWidth < COLUMNS_MIN);
  const render = renderBar && <div className="ed-render">{renderBar}</div>;
  return (
    <div className="editor" data-layout={wide ? "wide" : "narrow"} data-panels={columns ? "columns" : "tabs"}>
      {header}
      <div className="ed-main">
        <section className="ed-stage" aria-label={t("preview.label")}>{preview}</section>
        <div className="ed-side" ref={sideRef}>
          {columns ? (
            <div className="ed-panels">
              {panels.map((p) => (
                <section key={p.id} className="ed-panel" aria-labelledby={`ed-panel-${p.id}`}>
                  <h2 id={`ed-panel-${p.id}`} className="ed-panel-title">{p.label}</h2>
                  {p.content}
                </section>
              ))}
            </div>
          ) : (
            <Tabs value={tab} onValueChange={(v) => onTab(v as PanelId)} className="ed-tabs">
              <TabsList aria-label={t("panelsLabel")} className="w-full">
                {panels.map((p) => <TabsTrigger key={p.id} value={p.id}>{p.label}</TabsTrigger>)}
              </TabsList>
              {/* Radix ne monte que l'onglet actif : les libellés de champ restent uniques dans la page */}
              {panels.map((p) => <TabsContent key={p.id} value={p.id} className="ed-panel">{p.content}</TabsContent>)}
            </Tabs>
          )}
          {wide && render}
        </div>
      </div>
      <div className="ed-timeline" data-scroll-x>{timeline}</div>
      {!wide && render}
    </div>
  );
}
