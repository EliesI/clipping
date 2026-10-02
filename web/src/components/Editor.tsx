"use client";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { fetchEditor } from "@/lib/api";
import { historyReducer, initialMontage } from "@/lib/montage";
import type { EditorData } from "@/lib/types";
import { useAutosave } from "@/lib/useAutosave";
import { usePreviewAss } from "@/lib/usePreviewAss";
import Preview from "./Preview";
import Timeline from "./Timeline";
import type { Selection } from "./Timeline";

export default function Editor({ clipId }: { clipId: number }) {
  const [data, setData] = useState<EditorData | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    fetchEditor(clipId).then(setData).catch((e) => setError(String(e.message ?? e)));
  }, [clipId]);
  if (error) return <main className="editor-error">Impossible d&apos;ouvrir le clip : {error}</main>;
  if (!data) return <main className="editor-loading">Chargement du clip…</main>;
  return <EditorBody clipId={clipId} data={data} />;
}

// Monté une fois les données chargées : l'état du montage et l'enregistrement démarrent donc sur le bon montage.
function EditorBody({ clipId, data }: { clipId: number; data: EditorData }) {
  const [history, dispatch] = useReducer(historyReducer, data, (d) => ({ past: [], present: initialMontage(d), future: [] }));
  const montage = history.present;
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(montage.trim.start);
  const subs = usePreviewAss(clipId, montage);
  const save = useAutosave(clipId, montage, data.version);
  const onEnded = useCallback(() => setPlaying(false), []);
  const [selected, setSelected] = useState<Selection>(null);
  // Un déplacement demandé met la lecture en pause. À l'arrêt, l'aperçu remonte la position où la vidéo
  // s'est arrêtée : on l'ignore tant que le déplacement demandé n'est pas appliqué, sinon elle l'écraserait.
  // Vrai au montage : la vidéo pas encore chargée remonterait 0 au lieu du début du clip.
  const seeking = useRef(true);
  const onSeek = useCallback((t: number) => { seeking.current = true; setPlaying(false); setTime(t); }, []);
  const onTime = useCallback((t: number) => { if (!seeking.current) setTime(t); }, []);
  // effet du parent : il passe après ceux de l'aperçu, qui a donc déjà calé la vidéo sur la position demandée
  useEffect(() => { seeking.current = false; }, [time, playing]);
  // Ctrl+Z / Ctrl+Y : annuler / rétablir, sauf quand le focus est dans un champ
  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      const el = ev.target as HTMLElement | null;
      if (el?.closest("input, textarea, select, [contenteditable=true]") || !(ev.ctrlKey || ev.metaKey)) return;
      const key = ev.key.toLowerCase();
      if (key === "z" && !ev.shiftKey) { ev.preventDefault(); dispatch({ type: "undo" }); }
      else if (key === "y") { ev.preventDefault(); dispatch({ type: "redo" }); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <main>
      <h1>#{data.clip.id} — {data.clip.title}</h1>
      <div style={{ height: "70vh" }}>
        <Preview data={data} montage={montage} ass={subs?.ass ?? null} band={subs?.band ?? 0} playing={playing} time={time} onTime={onTime} onEnded={onEnded} />
      </div>
      <button onClick={() => setPlaying((p) => !p)}>{playing ? "Pause" : "Lecture"}</button>
      <span data-save={save.state}>{save.state === "conflict" ? " Conflit de version" : save.state === "invalid" ? ` Invalide : ${save.messages.join(", ")}` : ""}</span>
      <Timeline data={data} montage={montage} time={time} onSeek={onSeek} dispatch={dispatch} selected={selected} onSelect={setSelected} />
    </main>
  );
}
