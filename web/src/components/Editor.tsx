"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { fetchEditor, previewAss, type PreviewSubs } from "@/lib/api";
import type { EditorData, Montage } from "@/lib/types";
import Preview from "./Preview";

// provisoire : montage par défaut construit à partir du clip (la tâche 11 fournira initialMontage)
function defaultMontage(d: EditorData): Montage {
  return { trim: { start: d.clip.start, end: d.clip.end }, framing: [], words: {},
    style: { template: d.clip.template, overrides: {} }, title: {}, hook_keyword: d.clip.hook_keyword,
    bands: [], broll: [], music: [], voice_volume: 1 };
}

export default function Editor({ clipId }: { clipId: number }) {
  const [data, setData] = useState<EditorData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [subs, setSubs] = useState<PreviewSubs | null>(null);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  useEffect(() => {
    fetchEditor(clipId).then((d) => { setData(d); setTime((d.montage ?? defaultMontage(d)).trim.start); })
      .catch((e) => setError(String(e.message ?? e)));
  }, [clipId]);
  const montage = useMemo(() => (data ? data.montage ?? defaultMontage(data) : null), [data]);
  useEffect(() => {
    if (!montage) return;
    previewAss(clipId, montage).then(setSubs).catch((e) => setError(String(e.message ?? e)));
  }, [clipId, montage]);
  const onEnded = useCallback(() => setPlaying(false), []);
  if (error) return <main className="editor-error">Impossible d&apos;ouvrir le clip : {error}</main>;
  if (!data || !montage) return <main className="editor-loading">Chargement du clip…</main>;
  return (
    <main>
      <h1>#{data.clip.id} — {data.clip.title}</h1>
      <div style={{ height: "70vh" }}>
        <Preview data={data} montage={montage} ass={subs?.ass ?? null} band={subs?.band ?? 0} playing={playing} time={time} onTime={setTime} onEnded={onEnded} />
      </div>
      <button onClick={() => setPlaying((p) => !p)}>{playing ? "Pause" : "Lecture"}</button>
    </main>
  );
}
