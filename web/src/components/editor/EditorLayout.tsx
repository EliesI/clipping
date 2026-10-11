"use client";
// Agencement de l'éditeur, façon Opus Clip :
// - ≥ 768 px : transcription à gauche | aperçu au centre (barre d'outils au-dessus) | panneau et barre d'icônes à
//   droite ; timeline en bas. L'éditeur occupe la hauteur de la fenêtre, chaque colonne défile à l'intérieur ;
//   un clic sur l'icône active replie le panneau (plus de place pour l'aperçu) ;
// - < 768 px : aperçu en haut (≤ 55 dvh), icônes en rangée (la transcription en est une), panneau, timeline ;
//   la page défile verticalement, la timeline horizontalement dans son cadre.
// Un bloc choisi dans la timeline affiche ses réglages dans le panneau, avec un retour.
import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { ArrowLeft } from "lucide-react";
import { useTranslations } from "next-intl";
import Splitter from "./Splitter";
import "./editor.css";

const SIZES_KEY = "clipy.editor.sizes";
/** Tailles réglables (px) : transcription, panneau, timeline (null : sa hauteur naturelle). */
interface Sizes { left: number; side: number; timeline: number | null }
const DEFAULTS: Sizes = { left: 360, side: 320, timeline: null };

/** Tailles mémorisées dans le navigateur (au premier affichage : celles par défaut). */
function useSizes(): [Sizes, (patch: Partial<Sizes>) => void] {
  const [sizes, setSizes] = useState<Sizes>(() => {
    try { return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(SIZES_KEY) ?? "{}") }; } catch { return DEFAULTS; }
  });
  useEffect(() => { try { localStorage.setItem(SIZES_KEY, JSON.stringify(sizes)); } catch { /* non mémorisé */ } }, [sizes]);
  return [sizes, (patch) => setSizes((s) => ({ ...s, ...patch }))];
}

export type PanelId = "transcript" | "montage" | "framing" | "subtitles" | "style" | "media" | "help";
export interface PanelDef { id: PanelId; label: string; content: ReactNode; icon?: ReactNode }

const WIDE = "(min-width: 768px)";
/** Largeur de l'éditeur (px) à partir de laquelle transcription, aperçu et panneau tiennent côte à côte. */
export const WIDE_PX = 760;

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
  // agencement large selon la place réelle de l'éditeur (la barre latérale du backoffice en prend une partie) :
  // en dessous de WIDE_PX, une colonne qui défile ; au premier rendu, la largeur de la fenêtre
  const root = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState<number | null>(null);
  useEffect(() => {
    const el = root.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const wideMedia = useWide();
  const wide = width === null ? wideMedia : width >= WIDE_PX;
  const [stored, setSizes] = useSizes();
  // colonnes réduites quand la place manque, pour que l'aperçu garde au moins sa colonne minimale
  const sizes = width === null ? stored : { ...stored, left: Math.min(stored.left, Math.max(200, Math.round(width * 0.3))),
    side: Math.min(stored.side, Math.max(240, Math.round(width * 0.3))) };
  const vw = typeof window === "undefined" ? 1440 : window.innerWidth, vh = typeof window === "undefined" ? 900 : window.innerHeight;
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
    <nav className="ed-rail" aria-label={t("panelsLabel")} data-scroll-x={wide ? undefined : ""}>
      {all.map((p) => (
        <button key={p.id} type="button" className="ed-rail-btn" aria-pressed={!selection && current === p.id}
                onClick={() => onTab(wide && current === p.id && !selection ? null : p.id)}>
          {p.icon}<span>{p.label}</span>
        </button>
      ))}
    </nav>
  );

  return (
    <div ref={root} className="editor" data-layout={wide ? "wide" : "narrow"} data-panel={body ? "open" : "closed"}>
      {header}
      {wide ? (
        <div className="ed-main" style={{ gridTemplateColumns:
          `${sizes.left}px auto minmax(12rem, 1fr)${body ? ` auto ${sizes.side}px` : ""} 4.75rem` }}>
          <aside className="ed-left">{transcript}</aside>
          <Splitter dir="col" label={t("resize.left")} value={sizes.left} min={200} max={Math.max(240, vw * 0.5)}
                    onChange={(left) => setSizes({ left })} onReset={() => setSizes({ left: DEFAULTS.left })} />
          <section className="ed-stage" aria-label={t("preview.label")}>{preview}</section>
          {body && <>
            <Splitter dir="col" sign={-1} label={t("resize.side")} value={sizes.side} min={240} max={Math.max(280, vw * 0.4)}
                      onChange={(side) => setSizes({ side })} onReset={() => setSizes({ side: DEFAULTS.side })} />
            <div className="ed-side">{body}</div>
          </>}
          {rail}
        </div>
      ) : (
        <div className="ed-main">
          <section className="ed-stage" aria-label={t("preview.label")}>{preview}</section>
          {rail}
          {body && <div className="ed-side">{body}</div>}
        </div>
      )}
      {wide && (
        <Splitter dir="row" sign={-1} label={t("resize.timeline")} value={sizes.timeline ?? 260} min={70} max={Math.max(120, vh * 0.65)}
                  onChange={(timeline) => setSizes({ timeline })} onReset={() => setSizes({ timeline: null })} />
      )}
      <div className="ed-timeline" data-scroll-x style={wide && sizes.timeline ? { height: sizes.timeline } : undefined}>{timeline}</div>
      {overlays}
    </div>
  );
}
