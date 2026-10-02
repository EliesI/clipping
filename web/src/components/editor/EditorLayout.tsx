"use client";
// Agencement de l'éditeur selon la largeur (spec §6) :
// - ≥ 768 px : aperçu | panneaux côte à côte (autant de colonnes que la largeur le permet, plus étroites sous
//   1024 px), barre de rendu sous les panneaux, timeline en bas ; l'éditeur occupe la hauteur de la fenêtre ;
// - < 768 px : aperçu en haut (≤ 55 dvh), panneaux en onglets (seul l'actif est rendu), barre de rendu, timeline
//   en bas ; la page défile verticalement, la timeline horizontalement dans son propre cadre.
import { useSyncExternalStore, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import "./editor.css";

export type PanelId = "inspector" | "style" | "add";
export interface PanelDef { id: PanelId; label: string; content: ReactNode }

const WIDE = "(min-width: 768px)";

function subscribe(onChange: () => void) {
  const mq = window.matchMedia(WIDE);
  mq.addEventListener?.("change", onChange);
  return () => mq.removeEventListener?.("change", onChange);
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
  return (
    <div className="editor" data-layout={wide ? "wide" : "narrow"}>
      {header}
      <div className="ed-main">
        <section className="ed-stage" aria-label={t("preview.label")}>{preview}</section>
        <div className="ed-side">
          {wide ? (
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
          {renderBar && <div className="ed-render">{renderBar}</div>}
        </div>
      </div>
      <div className="ed-timeline" data-scroll-x>{timeline}</div>
    </div>
  );
}
