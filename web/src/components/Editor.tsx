"use client";
import { useCallback, useEffect, useEffectEvent, useReducer, useRef, useState } from "react";
import { fetchEditor } from "@/lib/api";
import { historyReducer, initialMontage, type Action, type HistoryAction } from "@/lib/montage";
import { fmtTime, renderBlocked, saveLabel } from "@/lib/panels";
import { shortcutFor } from "@/lib/shortcuts";
import type { EditorData } from "@/lib/types";
import { useAutosave } from "@/lib/useAutosave";
import { usePreviewAss } from "@/lib/usePreviewAss";
import AddPanel from "./AddPanel";
import Inspector from "./Inspector";
import Preview from "./Preview";
import RenderBar from "./RenderBar";
import StylePanel from "./StylePanel";
import Timeline from "./Timeline";
import type { Selection } from "./Timeline";

export default function Editor({ clipId }: { clipId: number }) {
  const [data, setData] = useState<EditorData | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    fetchEditor(clipId).then(setData).catch((e) => setError(String(e.message ?? e)));
  }, [clipId]);
  // après l'analyse de nouvelles bornes : plan et écrans partagés possibles à jour ; le corps de l'éditeur
  // reste monté, son montage et son historique sont gardés
  const reload = useCallback(() => { fetchEditor(clipId).then(setData).catch(() => {}); }, [clipId]);
  if (error) return <main className="editor-error">Impossible d&apos;ouvrir le clip : {error}</main>;
  if (!data) return <main className="editor-loading">Chargement du clip…</main>;
  return <EditorBody clipId={clipId} data={data} onReload={reload} />;
}

type Tab = "select" | "style" | "add";
const TABS: [Tab, string][] = [["select", "Sélection"], ["style", "Style"], ["add", "Ajouter"]];

// Monté une fois les données chargées : l'état du montage et l'enregistrement démarrent donc sur le bon montage.
function EditorBody({ clipId, data, onReload }: { clipId: number; data: EditorData; onReload: () => void }) {
  const [history, rawDispatch] = useReducer(historyReducer, data, (d) => ({ past: [], present: initialMontage(d), future: [] }));
  const montage = history.present;
  const readOnly = !data.source_available;
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(montage.trim.start);
  const subs = usePreviewAss(clipId, montage);
  const save = useAutosave(clipId, montage, data.version);
  const pending = montage !== save.saved;
  const onEnded = useCallback(() => setPlaying(false), []);
  const [selected, setSelected] = useState<Selection>(null);
  const [tab, setTab] = useState<Tab>("select");
  const [assets, setAssets] = useState(data.assets);
  const onAsset = useCallback((name: string) => setAssets((a) => (a.includes(name) ? a : [...a, name].sort())), []);
  const onSelect = useCallback((s: Selection) => { setSelected(s); if (s) setTab("select"); }, []);

  // Toute retouche passe par `dispatch` (rien en lecture seule). `edit` regroupe les modifications successives
  // d'un même champ (frappe, curseur) en une seule annulation ; quitter le champ clôt le regroupement.
  const lastField = useRef<string | null>(null);
  const dispatch = useCallback((a: HistoryAction) => {
    if (readOnly) return;
    lastField.current = null;
    rawDispatch(a);
  }, [readOnly]);
  const edit = useCallback((key: string, a: Action) => {
    if (readOnly) return;
    rawDispatch({ ...a, merge: lastField.current === key });
    lastField.current = key;
  }, [readOnly]);
  const endEdit = useCallback(() => { lastField.current = null; }, []);

  // Un déplacement demandé met la lecture en pause. À l'arrêt, l'aperçu remonte la position où la vidéo
  // s'est arrêtée : on l'ignore tant que le déplacement demandé n'est pas appliqué, sinon elle l'écraserait.
  // Vrai au montage : la vidéo pas encore chargée remonterait 0 au lieu du début du clip.
  const seeking = useRef(true);
  const onSeek = useCallback((t: number) => { seeking.current = true; setPlaying(false); setTime(t); }, []);
  const onTime = useCallback((t: number) => { if (!seeking.current) setTime(t); }, []);
  // effet du parent : il passe après ceux de l'aperçu, qui a donc déjà calé la vidéo sur la position demandée
  useEffect(() => { seeking.current = false; }, [time, playing]);

  const togglePlay = () => {
    if (playing) { setPlaying(false); return; }
    // hors du clip (ou à sa fin) : la lecture repart du début du clip
    if (time < montage.trim.start || time >= montage.trim.end - 0.05) onSeek(montage.trim.start);
    setPlaying(true);
  };

  // glisser en cours dans la timeline : annuler / rétablir sont ignorés (il fusionne ses mouvements dans l'historique)
  const dragging = useRef(false);
  const onDragChange = useCallback((d: boolean) => { dragging.current = d; }, []);

  const onKey = useEffectEvent((ev: KeyboardEvent) => {
    const el = ev.target as HTMLElement | null;
    const inField = !!el?.closest("input, textarea, select, [contenteditable=true]");
    const action = shortcutFor(ev, { inField, dragging: dragging.current });
    if (!action) return;
    ev.preventDefault();
    // Espace sur un bouton qui a le focus le cliquerait aussi au relâchement : on lui retire le focus
    if (el instanceof HTMLButtonElement) el.blur();
    const fps = data.plan?.fps ?? data.video.fps;
    switch (action) {
      case "play": togglePlay(); break;
      case "prev": onSeek(Math.max(0, time - 1 / fps)); break;
      case "next": onSeek(Math.min(data.video.duration, time + 1 / fps)); break;
      case "cut": if (data.plan) dispatch({ type: "split", at: time, plan: data.plan }); break;
      case "undo": dispatch({ type: "undo" }); break;
      case "redo": dispatch({ type: "redo" }); break;
    }
  });
  useEffect(() => {
    const handler = (ev: KeyboardEvent) => onKey(ev);
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  const label = saveLabel(save.state, save.messages, pending);
  const blocked = renderBlocked({ readOnly, state: save.state, pending,
    untouched: data.montage === null && save.version === data.version });

  return (
    <main className="editor">
      <header className="ed-top">
        <div className="ed-title" title={data.clip.title}>#{data.clip.id} — {data.clip.title}</div>
        <div className="ed-actions">
          <span className={`save-state ${save.state}`} data-save={save.state} role="status">{label}</span>
          <button type="button" title="Annuler (Ctrl+Z)" disabled={readOnly || history.past.length === 0}
                  onClick={() => dispatch({ type: "undo" })}>Annuler</button>
          <button type="button" title="Rétablir (Ctrl+Y)" disabled={readOnly || history.future.length === 0}
                  onClick={() => dispatch({ type: "redo" })}>Rétablir</button>
        </div>
      </header>
      {readOnly && <div className="banner">La vidéo source a été supprimée : ce clip est en lecture seule</div>}
      {save.state === "conflict" && (
        <div className="banner">
          Ce montage a été modifié ailleurs
          <button type="button" onClick={() => window.location.reload()}>Recharger</button>
        </div>
      )}
      <div className="ed-layout">
        <section className="ed-stage">
          <div className="ed-preview">
            <Preview data={data} montage={montage} ass={subs?.ass ?? null} band={subs?.band ?? 0} playing={playing}
                     time={time} onTime={onTime} onEnded={onEnded} />
          </div>
          {subs?.notice && <p className="preview-notice" role="status">{subs.notice}</p>}
          <div className="transport">
            <button type="button" title="Début du clip" aria-label="Début du clip" onClick={() => onSeek(montage.trim.start)}>⏮</button>
            <button type="button" className="play" title="Lecture / pause (Espace)" aria-label={playing ? "Pause" : "Lecture"}
                    onClick={togglePlay}>{playing ? "⏸" : "▶"}</button>
            <span className="time">{fmtTime(Math.max(0, time - montage.trim.start))} / {fmtTime(montage.trim.end - montage.trim.start)}</span>
          </div>
          <p className="hint">Espace : lecture · ← → : image par image · C : couper le cadrage · Ctrl+Z / Ctrl+Y : annuler / rétablir</p>
        </section>
        <aside className="ed-side">
          <nav className="tabs" role="tablist">
            {TABS.map(([t, l]) => (
              <button key={t} type="button" role="tab" aria-selected={tab === t} className={tab === t ? "active" : ""}
                      onClick={() => setTab(t)}>{l}</button>
            ))}
          </nav>
          {/* seul l'onglet actif est rendu : ses libellés de champ restent uniques dans la page */}
          <fieldset className="panel" disabled={readOnly} onBlur={endEdit}>
            {tab === "select" && <Inspector data={data} montage={montage} selected={selected} assets={assets}
                                            dispatch={dispatch} edit={edit} onSelect={onSelect} />}
            {tab === "style" && <StylePanel data={data} montage={montage} dispatch={dispatch} edit={edit} />}
            {tab === "add" && <AddPanel clipId={clipId} montage={montage} time={time} assets={assets} onAsset={onAsset}
                                        dispatch={dispatch} onSelect={onSelect} />}
          </fieldset>
          <RenderBar clipId={clipId} blocked={blocked} onAnalyzed={onReload} />
        </aside>
      </div>
      <Timeline data={data} montage={montage} time={time} onSeek={onSeek} dispatch={dispatch} selected={selected}
                onSelect={onSelect} onDragChange={onDragChange} />
    </main>
  );
}
