"use client";
import { useEffect, useState } from "react";
import { EMPTY_ASS, previewAss, type PreviewSubs } from "./api";
import type { Montage } from "./types";

/** Sous-titres de l'aperçu ; `notice` : pourquoi ils manquent (null s'ils sont à jour). */
export interface PreviewState extends PreviewSubs { notice: string | null; }

/** Sous-titres ASS et hauteur du bandeau titre, recalculés 150 ms après la dernière retouche. S'ils ne peuvent
 * pas être calculés (bornes pas encore analysées, montage invalide, erreur), l'aperçu est vidé : jamais les
 * anciens sous-titres, décalés par rapport aux nouvelles bornes. */
export function usePreviewAss(clipId: number, montage: Montage): PreviewState | null {
  const [subs, setSubs] = useState<PreviewState | null>(null);
  useEffect(() => {
    let alive = true;
    const timer = setTimeout(() => {
      previewAss(clipId, montage)
        .then((s) => { if (alive) setSubs({ ...s, notice: null }); })
        .catch((e) => { if (alive) setSubs({ ass: EMPTY_ASS, band: 0, notice: String((e as Error).message ?? e) }); });
    }, 150);
    return () => { alive = false; clearTimeout(timer); };
  }, [clipId, montage]);
  return subs;
}
