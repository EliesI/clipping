// Composition d'une image de sortie à l'instant t, avec les règles de compose() et de prepare_from : ce que montre
// l'aperçu, et les cadres que la fenêtre de recadrage affiche sur l'image source.
import { drawBlurred, drawCamsplit, drawFitBox, drawGame, type Source } from "./draw";
import { camRect, composeRects, frameAt, gameRect, gameRects, panelRects, singleRect, stackRects,
  type Composition, type FrameSpec } from "./framing";
import { effectiveLayout, gameBand, templateConfig } from "./layout";
import type { EditorData, Montage } from "./types";

export const OUT_W = 1080, OUT_H = 1920, FACE_FRAC = 0.28;

/** Mode de l'image : webcam + jeu (tout le clip), jeu sur fond flou, capture, écran partagé ou cadre unique. */
export type Mode = "camsplit" | "game" | "fit" | "stack" | "single";

export interface Composed {
  mode: Mode;
  f: FrameSpec;
  comp: Composition;
  /** Rectangles source [x, y, l, h] montés à l'image : cadre unique, deux panneaux, bande de jeu, ou webcam puis jeu. */
  src: number[][];
  game: { frac: number; offsetY: number; x: number } | null;
  cam: { box: number[]; camH: number } | null;
}

export function composeAt(data: EditorData, m: Montage, t: number, band: number): Composed | null {
  const plan = data.plan;
  if (!plan) return null;
  const w = data.video.width, h = data.video.height, f = frameAt(plan, t, m);
  const eff = effectiveLayout(data, m);
  if (eff.kind === "camsplit") {
    const camH = eff.camH;
    return { mode: "camsplit", f, comp: composeRects("S0", 0, OUT_W, OUT_H), game: null, cam: { box: eff.box, camH },
      src: [camRect(eff.box, w, h, OUT_W, camH), gameRect(w, h, f.gx, OUT_W, OUT_H - camH)] };
  }
  // comme prepare_from : modèle camsplit sans webcam → jeu sur fond flou centré, sauf segments du montage
  const auto = eff.kind === "game" && !f.segLayout;
  const raw = auto ? "GAME" : f.layout;
  const manual = f.panels && f.panels.length === 2;
  const layout = raw === "STACK" && !manual && !(f.sx && f.sy && f.size) ? "S0" : raw;
  const comp = composeRects(layout, band, OUT_W, OUT_H);
  if (layout === "GAME") {
    const g = gameBand(templateConfig(data, m)), x = auto ? 0.5 : f.x;
    return { mode: "game", f, comp, cam: null, game: { ...g, x },
      src: [gameRects(w, h, g.frac, x, OUT_W, comp.areaH, g.offsetY)[0]] };
  }
  if (layout === "FIT") {
    const [bx, by, bw, bh] = f.box ?? [0, 0, 1, 1];
    return { mode: "fit", f, comp, cam: null, game: null, src: [[bx * w, by * h, bw * w, bh * h]] };
  }
  if (layout === "STACK")
    return { mode: "stack", f, comp, cam: null, game: null,
      src: manual ? panelRects(w, h, f.panels!, OUT_W, comp.areaH)
        : stackRects(w, h, f.sx!, f.sy!, f.size!, FACE_FRAC, OUT_W, comp.areaH) };
  return { mode: "single", f, comp, cam: null, game: null, src: [singleRect(w, h, f.x, f.zoom, OUT_W, comp.areaH, f.y)] };
}

/** Dessine la composition (sans B-roll ni sous-titres) sur un canvas OUT_W × OUT_H. */
export function drawComposed(ctx: CanvasRenderingContext2D, v: Source, data: EditorData, c: Composed) {
  const w = data.video.width, h = data.video.height;
  ctx.fillStyle = "black"; ctx.fillRect(0, 0, OUT_W, OUT_H);
  if (c.mode === "camsplit") { drawCamsplit(ctx, v, w, h, c.cam!.box, c.cam!.camH, c.f.gx, OUT_W, OUT_H); return; }
  if (c.comp.band) drawBlurred(ctx, v, w, h, c.comp.band, 32, 0.6);   // band_background
  const area = c.comp.panels[0];
  if (c.mode === "game") drawGame(ctx, v, w, h, c.game!.frac, c.game!.x, c.game!.offsetY, area);
  else if (c.mode === "fit") drawFitBox(ctx, v, w, h, c.f.box, area);
  else c.src.forEach(([x, y, sw, sh], j) => ctx.drawImage(v, x, y, sw, sh, ...(c.comp.panels[j] as [number, number, number, number])));
}
