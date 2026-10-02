"use client";
import { useEffect, useState } from "react";
import { previewAss, type PreviewSubs } from "./api";
import type { Montage } from "./types";

/** Sous-titres ASS et hauteur du bandeau titre, recalculés 150 ms après la dernière retouche. */
export function usePreviewAss(clipId: number, montage: Montage): PreviewSubs | null {
  const [subs, setSubs] = useState<PreviewSubs | null>(null);
  useEffect(() => {
    let alive = true;
    const timer = setTimeout(() => {
      previewAss(clipId, montage).then((s) => { if (alive && s) setSubs(s); }).catch(() => {});
    }, 150);
    return () => { alive = false; clearTimeout(timer); };
  }, [clipId, montage]);
  return subs;
}
