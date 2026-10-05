"use client";
// Vignettes et forme d'onde de la timeline (routes editor/strip.jpg et editor/waveform), sur la plage affichée
// arrondie à la seconde comme le serveur (clé de cache stable pendant de petits déplacements des bornes).
import { useEffect, useState } from "react";
import { apiFetch, BACKEND } from "./api";

export interface Strip { url: string; lo: number; hi: number; n: number; frameW: number; frameH: number }
export interface Wave { start: number; rate: number; peaks: number[] }

export function mediaSpan(view: [number, number]): [number, number] {
  return [Math.max(0, Math.floor(view[0])), Math.ceil(view[1])];
}

export function useTimelineMedia(clipId: number, view: [number, number], enabled: boolean) {
  const [lo, hi] = mediaSpan(view);
  const [strip, setStrip] = useState<Strip | null>(null);
  const [wave, setWave] = useState<Wave | null>(null);
  useEffect(() => {
    if (!enabled || hi <= lo) return;
    let alive = true;
    const url = `${BACKEND}/clips/${clipId}/editor/strip.jpg?start=${lo}&end=${hi}`;
    const img = new Image();
    img.onload = () => {
      const n = Math.max(1, hi - lo);
      if (alive) setStrip({ url, lo, hi, n, frameW: img.naturalWidth / n, frameH: img.naturalHeight });
    };
    img.src = url;
    apiFetch(`${BACKEND}/clips/${clipId}/editor/waveform?start=${lo}&end=${hi}`)
      .then((r) => (r.ok ? r.json() : null)).then((w) => { if (alive && w) setWave(w); }).catch(() => {});
    return () => { alive = false; };
  }, [clipId, lo, hi, enabled]);
  return { strip, wave };
}
