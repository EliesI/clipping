// Mise en page effective d'un clip, avec la même règle que prepare_from (clipfactory/pipeline/render/prepare.py) :
// modèle camsplit + zone de webcam (celle du montage, sinon celle de la vidéo) → webcam en haut, jeu en bas ;
// modèle camsplit sans webcam → jeu sur fond flou ; sinon → cadrage du plan (image par image).
import type { EditorData, Montage } from "./types";

export type EffectiveLayout =
  | { kind: "camsplit"; box: number[]; camH: number }
  | { kind: "game"; frac: number; offsetY: number }
  | { kind: "plan" };

type Conf = { layout?: string; camsplit?: { cam_h?: number; sharpen?: number }; game_band?: { frac?: number; offset_y?: number } };

export function templateConfig(data: Pick<EditorData, "templates">, m: Pick<Montage, "style">): Conf {
  const base = (data.templates[m.style.template] ?? {}) as Conf;
  const over = m.style.overrides as Conf;
  return { ...base, ...over, camsplit: { ...base.camsplit, ...over.camsplit },
           game_band: { ...base.game_band, ...over.game_band } };
}

export function gameBand(conf: Conf): { frac: number; offsetY: number } {
  return { frac: conf.game_band?.frac ?? 0.7, offsetY: conf.game_band?.offset_y ?? -80 };
}

/** Action « changer de modèle » : retire les recadrages manuels si la mise en page du modèle change. */
export function templateAction(data: Pick<EditorData, "templates">, m: Pick<Montage, "style" | "cam_box">, name: string) {
  const kind = (n: string) => ((data.templates[n] ?? {}) as Conf).layout === "camsplit" ? "camsplit" : "plan";
  const current = (m.style.overrides as Conf).layout ?? kind(m.style.template);
  // une zone de webcam choisie garde la mise en page webcam + jeu (setTemplate)
  const next = m.cam_box && m.cam_box.length === 4 ? "camsplit" : kind(name);
  return { type: "setTemplate" as const, name, dropFraming: current !== next };
}

export function effectiveLayout(data: Pick<EditorData, "templates" | "video">,
                                m: Pick<Montage, "style" | "cam_box">): EffectiveLayout {
  const conf = templateConfig(data, m);
  if (conf.layout !== "camsplit") return { kind: "plan" };
  const box = m.cam_box ?? data.video.cam_box ?? null;
  if (box && box.length === 4) return { kind: "camsplit", box, camH: conf.camsplit?.cam_h ?? 608 };
  return { kind: "game", ...gameBand(conf) };
}
