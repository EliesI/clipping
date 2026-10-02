"use client";
import { useEffect, useState } from "react";
import { fetchEditor } from "@/lib/api";
import type { EditorData } from "@/lib/types";

export default function Editor({ clipId }: { clipId: number }) {
  const [data, setData] = useState<EditorData | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { fetchEditor(clipId).then(setData).catch((e) => setError(String(e.message ?? e))); }, [clipId]);
  if (error) return <main className="editor-error">Impossible d&apos;ouvrir le clip : {error}</main>;
  if (!data) return <main className="editor-loading">Chargement du clip…</main>;
  return <main><h1>#{data.clip.id} — {data.clip.title}</h1></main>;
}
