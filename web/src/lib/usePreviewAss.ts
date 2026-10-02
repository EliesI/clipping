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
        .catch((e) => { if (alive) setSubs({ ass: EMPTY_ASS, band: 0, notice: notice(e) }); });
    }, 150);
    return () => { alive = false; clearTimeout(timer); };
  }, [clipId, montage]);
  return subs;
}
