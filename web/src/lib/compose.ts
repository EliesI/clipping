// Composition d'une image de sortie à l'instant t, avec les règles de compose() et de prepare_from : ce que montre
// l'aperçu, et les cadres que la fenêtre de recadrage affiche sur l'image source.
import { drawBlurred, drawCamsplit, drawFitBox, drawGame, drawScene, type Source } from "./draw";
import { camRect, composeRects, frameAt, gameRect, gameRects, panelRects, singleRect, stackRects, zoneScene,
  type CamSpec, type Composition, type FrameSpec, type GameSpec, type Scene, type ShotFrame } from "./framing";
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
  /** Instant source de l'image. */
  t: number;
  /** Zones de l'image (comme zone_scene) : celles du segment si elles sont réglées (`zoned`), sinon automatiques. */
  scene: Scene;
  zoned: boolean;
}

const frameOf = (f: FrameSpec, layout: FrameSpec["layout"], x: number, manual: boolean): ShotFrame => ({
  layout, x, zoom: f.zoom, y: f.y, sx: f.sx, sy: f.sy, size: f.size, box: f.box, panels: manual ? f.panels : null,
  gx: f.gx, zones: f.zones, bg: f.bg });

export function composeAt(data: EditorData, m: Montage, t: number, band: number): Composed | null {
  const plan = data.plan;
  if (!plan) return null;
  const w = data.video.width, h = data.video.height, f = frameAt(plan, t, m);
  const eff = effectiveLayout(data, m);
  const conf = templateConfig(data, m);
  const zoned = f.zones != null;
  if (eff.kind === "camsplit") {
    const camH = eff.camH;
    const cam: CamSpec = { box: eff.box, camH, sharpen: conf.camsplit?.sharpen ?? 0.8 };
    return { mode: "camsplit", f, comp: composeRects("S0", 0, OUT_W, OUT_H), game: null, cam: { box: eff.box, camH },
      src: [camRect(eff.box, w, h, OUT_W, camH), gameRect(w, h, f.gx, OUT_W, OUT_H - camH)], t, zoned,
      scene: zoneScene(w, h, frameOf(f, f.layout, f.x, !!f.panels), FACE_FRAC, OUT_W, OUT_H, 0, cam, gameBand(conf)) };
  }
  // comme prepare_from : modèle camsplit sans webcam → jeu sur fond flou centré, sauf segments du montage
  const auto = eff.kind === "game" && !f.segLayout;
  const raw = auto ? "GAME" : f.layout;
  const manual = f.panels && f.panels.length === 2;
  const layout = raw === "STACK" && !manual && !(f.sx && f.sy && f.size) ? "S0" : raw;
  const comp = composeRects(layout, band, OUT_W, OUT_H);
  const g: GameSpec = gameBand(conf), x = layout === "GAME" && auto ? 0.5 : f.x;
  const common = { f, comp, t, zoned, scene: zoneScene(w, h, frameOf(f, layout, x, !!manual), FACE_FRAC, OUT_W, OUT_H, band, null, g) };
  if (layout === "GAME")
    return { ...common, mode: "game", cam: null, game: { ...g, x }, src: [gameRects(w, h, g.frac, x, OUT_W, comp.areaH, g.offsetY)[0]] };
  if (layout === "FIT") {
    const [bx, by, bw, bh] = f.box ?? [0, 0, 1, 1];
    return { ...common, mode: "fit", cam: null, game: null, src: [[bx * w, by * h, bw * w, bh * h]] };
  }
  if (layout === "STACK")
    return { ...common, mode: "stack", cam: null, game: null,
      src: manual ? panelRects(w, h, f.panels!, OUT_W, comp.areaH)
        : stackRects(w, h, f.sx!, f.sy!, f.size!, FACE_FRAC, OUT_W, comp.areaH) };
  return { ...common, mode: "single", cam: null, game: null, src: [singleRect(w, h, f.x, f.zoom, OUT_W, comp.areaH, f.y)] };
}

/** Dessine la composition (sans B-roll ni sous-titres) sur un canvas OUT_W × OUT_H. */
export function drawComposed(ctx: CanvasRenderingContext2D, v: Source, data: EditorData, c: Composed) {
  const w = data.video.width, h = data.video.height;
  ctx.fillStyle = "black"; ctx.fillRect(0, 0, OUT_W, OUT_H);
  if (c.zoned) { drawScene(ctx, v, w, h, c.scene, c.comp.band); return; }
  if (c.mode === "camsplit") { drawCamsplit(ctx, v, w, h, c.cam!.box, c.cam!.camH, c.f.gx, OUT_W, OUT_H,
    c.scene.placements.find((p) => p.role === "cam")?.sharp ?? 0); return; }
  if (c.comp.band) drawBlurred(ctx, v, w, h, c.comp.band, 32, 0.6);   // band_background
  const area = c.comp.panels[0];
  if (c.mode === "game") drawGame(ctx, v, w, h, c.game!.frac, c.game!.x, c.game!.offsetY, area);
  else if (c.mode === "fit") drawFitBox(ctx, v, w, h, c.f.box, area);
  else c.src.forEach(([x, y, sw, sh], j) => ctx.drawImage(v, x, y, sw, sh, ...(c.comp.panels[j] as [number, number, number, number])));
}

/** Incrustations actives à l'instant source `t` (comme paint_overlays), dans l'ordre (la dernière devant). */
export const activeOverlays = (m: Pick<Montage, "overlays">, t: number) =>
  (m.overlays ?? []).map((o, i) => ({ o, i })).filter(({ o }) => o.start - 1e-6 <= t && t < o.end - 1e-6);
