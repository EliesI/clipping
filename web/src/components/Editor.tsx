"use client";
import { useCallback, useEffect, useReducer, useState } from "react";
import { fetchEditor } from "@/lib/api";
import { historyReducer, initialMontage } from "@/lib/montage";
import type { EditorData } from "@/lib/types";
import { useAutosave } from "@/lib/useAutosave";
import { usePreviewAss } from "@/lib/usePreviewAss";
import Preview from "./Preview";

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
  const [history] = useReducer(historyReducer, data, (d) => ({ past: [], present: initialMontage(d), future: [] }));
  const montage = history.present;
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(montage.trim.start);
  const subs = usePreviewAss(clipId, montage);
  const save = useAutosave(clipId, montage, data.version);
  const onEnded = useCallback(() => setPlaying(false), []);
  return (
    <main>
      <h1>#{data.clip.id} — {data.clip.title}</h1>
      <div style={{ height: "70vh" }}>
        <Preview data={data} montage={montage} ass={subs?.ass ?? null} band={subs?.band ?? 0} playing={playing} time={time} onTime={setTime} onEnded={onEnded} />
      </div>
      <button onClick={() => setPlaying((p) => !p)}>{playing ? "Pause" : "Lecture"}</button>
      <span data-save={save.state}>{save.state === "conflict" ? " Conflit de version" : save.state === "invalid" ? ` Invalide : ${save.messages.join(", ")}` : ""}</span>
    </main>
  );
}
