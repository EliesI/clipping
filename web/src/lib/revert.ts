import { saveMontage, startRender } from "./api";

/** Retour à la version originale : le montage est effacé (avec la version courante, comme un enregistrement) puis,
 * si un montage avait pu être rendu, le rendu d'origine est relancé (il avait remplacé le fichier du clip). */
export async function revertToOriginal(clipId: number, version: number, rerender: boolean): Promise<void> {
  await saveMontage(clipId, version, null);
  if (rerender) await startRender(clipId);
}
