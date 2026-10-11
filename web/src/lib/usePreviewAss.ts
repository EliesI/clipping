"use client";
import { useEffect, useState } from "react";
import { ApiError, EMPTY_ASS, ValidationError, previewAss, type PreviewSubs } from "./api";
import { msg, type Msg } from "./msg";
import type { Montage } from "./types";

/** Sous-titres de l'aperçu ; `notice` : pourquoi ils manquent (null s'ils sont à jour). */
export interface PreviewState extends PreviewSubs { notice: Msg | null; }

/** Pourquoi l'ASS n'a pu être calculé : bornes pas encore analysées (409), montage refusé (422, détail de l'API
 * repris tel quel, spec §4.5) ou autre erreur. */
function notice(e: unknown): Msg {
  if (e instanceof ValidationError) return msg("editor.preview.invalid", { detail: e.messages.join(" ; ") });
  if (e instanceof ApiError && e.status === 409) return msg("editor.preview.pending");
  return msg("editor.preview.failed");
}

/** Sous-titres ASS et hauteur du bandeau titre, recalculés `delay` ms après la dernière retouche (plus court au
 * survol des modèles) ; une requête dépassée est annulée. S'ils ne peuvent pas être calculés (bornes pas encore
 * analysées, montage invalide, erreur), l'aperçu est vidé : jamais les anciens sous-titres, décalés par rapport aux
 * nouvelles bornes. */
export function usePreviewAss(clipId: number, montage: Montage, delay = 150): PreviewState | null {
  const [subs, setSubs] = useState<PreviewState | null>(null);
  useEffect(() => {
    let alive = true;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      previewAss(clipId, montage, ctrl.signal)
        .then((s) => { if (alive) setSubs({ ...s, notice: null }); })
        .catch((e) => { if (alive) setSubs({ ass: EMPTY_ASS, band: 0, phrases: [], boxes: {}, notice: notice(e) }); });
    }, delay);
    return () => { alive = false; clearTimeout(timer); ctrl.abort(); };
  }, [clipId, montage, delay]);
  return subs;
}
