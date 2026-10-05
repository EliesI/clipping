"use client";
// Agencement de l'éditeur selon la largeur (spec §6) :
// - ≥ 768 px : aperçu | un panneau à onglets par tâche (Montage, Cadrage, Sous-titres, Style, Médias), barre de rendu
//   dessous, timeline en bas ; un bloc choisi dans la timeline affiche ses réglages à la place, avec un retour ;
//   l'éditeur occupe la hauteur de la fenêtre (un seul panneau large : rien de coupé, moins de défilement) ;
// - < 768 px : aperçu en haut (≤ 55 dvh), panneaux en onglets (seul l'actif est rendu), timeline, puis barre de
//   rendu collée en bas de l'écran ; la page défile verticalement, la timeline horizontalement dans son cadre.
import { useSyncExternalStore, type ReactNode } from "react";
import { ArrowLeft } from "lucide-react";
import { useTranslations } from "next-intl";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import "./editor.css";

export type PanelId = "montage" | "framing" | "subtitles" | "style" | "media";
export interface PanelDef { id: PanelId; label: string; content: ReactNode; icon?: ReactNode }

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

export default function EditorLayout({ header, preview, panels, renderBar, timeline, tab, onTab, overlays, selection }: {
  header?: ReactNode; preview: ReactNode; panels: PanelDef[]; renderBar?: ReactNode; timeline: ReactNode;
  /** Fenêtres et menus ouverts par-dessus l'éditeur. */
  overlays?: ReactNode;
  /** Réglages du bloc choisi dans la timeline, affichés à la place de l'onglet ; `onBack` y revient. */
  selection?: { content: ReactNode; onBack: () => void } | null;
  /** Onglet actif sous 768 px (une sélection dans la timeline ramène à l'inspecteur). */
  tab: PanelId; onTab: (tab: PanelId) => void;
}) {
  const t = useTranslations("editor");
  const wide = useWide();
  const render = renderBar && <div className="ed-render">{renderBar}</div>;
  return (
    <div className="editor" data-layout={wide ? "wide" : "narrow"} data-panels="tabs">
      {header}
      <div className="ed-main">
        <section className="ed-stage" aria-label={t("preview.label")}>{preview}</section>
        <div className="ed-side">
          <Tabs value={selection ? "" : tab} onValueChange={(v) => onTab(v as PanelId)} className="ed-tabs">
              <TabsList aria-label={t("panelsLabel")} className="w-full">
                {panels.map((p) => <TabsTrigger key={p.id} value={p.id}>{p.icon}{p.label}</TabsTrigger>)}
              </TabsList>
              {/* Radix ne monte que l'onglet actif : les libellés de champ restent uniques dans la page */}
              {selection ? (
                <div className="ed-panel ed-selection">
                  <button type="button" className="ed-back" onClick={selection.onBack}>
                    <ArrowLeft aria-hidden="true" />{t("selectionBack")}
                  </button>
                  {selection.content}
                </div>
              ) : panels.map((p) => <TabsContent key={p.id} value={p.id} className="ed-panel">{p.content}</TabsContent>)}
            </Tabs>
          {wide && render}
        </div>
      </div>
      <div className="ed-timeline" data-scroll-x>{timeline}</div>
      {!wide && render}
      {overlays}
    </div>
  );
}
