"use client";
// Agencement de l'éditeur, façon Opus Clip :
// - ≥ 768 px : transcription à gauche | aperçu au centre (barre d'outils au-dessus) | panneau et barre d'icônes à
//   droite ; timeline en bas. L'éditeur occupe la hauteur de la fenêtre, chaque colonne défile à l'intérieur ;
//   un clic sur l'icône active replie le panneau (plus de place pour l'aperçu) ;
// - < 768 px : aperçu en haut (≤ 55 dvh), icônes en rangée (la transcription en est une), panneau, timeline ;
//   la page défile verticalement, la timeline horizontalement dans son cadre.
// Un bloc choisi dans la timeline affiche ses réglages dans le panneau, avec un retour.
import { useSyncExternalStore, type ReactNode } from "react";
import { ArrowLeft } from "lucide-react";
import { useTranslations } from "next-intl";
import "./editor.css";

export type PanelId = "transcript" | "montage" | "framing" | "subtitles" | "style" | "media";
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

interface Props {
  header?: ReactNode;
  /** Colonne de gauche (≥ 768 px) ; sous 768 px, c'est le panneau « transcript ». */
  transcript: ReactNode;
  /** Aperçu et sa barre d'outils. */
  preview: ReactNode;
  /** Panneaux de la barre d'icônes (sans la transcription). */
  panels: PanelDef[];
  timeline: ReactNode;
  /** Panneau ouvert (null : replié, ≥ 768 px seulement). */
  tab: PanelId | null; onTab: (tab: PanelId | null) => void;
  /** Fenêtres et menus ouverts par-dessus l'éditeur. */
  overlays?: ReactNode;
  /** Réglages du bloc choisi dans la timeline, affichés dans le panneau ; `onBack` y revient. */
  selection?: { content: ReactNode; onBack: () => void } | null;
  transcriptLabel: string; transcriptIcon?: ReactNode;
}

export default function EditorLayout({ header, transcript, preview, panels, timeline, tab, onTab, overlays, selection,
  transcriptLabel, transcriptIcon }: Props) {
  const t = useTranslations("editor");
  const wide = useWide();
  // sous 768 px, la transcription est un panneau comme les autres, et un panneau est toujours ouvert
  const all: PanelDef[] = wide ? panels : [{ id: "transcript", label: transcriptLabel, icon: transcriptIcon, content: transcript }, ...panels];
  const current = (wide && tab === "transcript" ? null : tab) ?? (wide ? null : "transcript");
  const active = all.find((p) => p.id === current) ?? null;
  const body = selection ? (
    <div className="ed-panel ed-selection">
      <button type="button" className="ed-back" onClick={selection.onBack}><ArrowLeft aria-hidden="true" />{t("selectionBack")}</button>
      {selection.content}
    </div>
  ) : active ? <div className="ed-panel" role="tabpanel" aria-label={active.label}>{active.content}</div> : null;

  const rail = (
    <nav className="ed-rail" aria-label={t("panelsLabel")}>
      {all.map((p) => (
        <button key={p.id} type="button" className="ed-rail-btn" aria-pressed={!selection && current === p.id}
                onClick={() => onTab(wide && current === p.id && !selection ? null : p.id)}>
          {p.icon}<span>{p.label}</span>
        </button>
      ))}
    </nav>
  );

  return (
    <div className="editor" data-layout={wide ? "wide" : "narrow"} data-panel={body ? "open" : "closed"}>
      {header}
      {wide ? (
        <div className="ed-main">
          <aside className="ed-left">{transcript}</aside>
          <section className="ed-stage" aria-label={t("preview.label")}>{preview}</section>
          {body && <div className="ed-side">{body}</div>}
          {rail}
        </div>
      ) : (
        <div className="ed-main">
          <section className="ed-stage" aria-label={t("preview.label")}>{preview}</section>
          {rail}
          {body && <div className="ed-side">{body}</div>}
        </div>
      )}
      <div className="ed-timeline" data-scroll-x>{timeline}</div>
      {overlays}
    </div>
  );
}
