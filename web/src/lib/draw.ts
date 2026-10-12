// Dessins de l'aperçu sur le canvas 1080×1920, avec les mêmes règles que le moteur de rendu.
import { camRect, coverRect, gameRect, gameRects, normRect, type Scene } from "./framing";
import type { Overlay } from "./types";

export type Source = HTMLVideoElement | HTMLImageElement;

/** Image source étirée en « cover » dans [x, y, l, h], floutée et assombrie (fonds de band_background et fit_box). */
export function drawBlurred(ctx: CanvasRenderingContext2D, src: Source, sw: number, sh: number, [x, y, w, h]: number[],
                            blur: number, light: number) {
  const sc = Math.max(w / sw, h / sh);
  ctx.save();
  ctx.beginPath(); ctx.rect(x, y, w, h); ctx.clip();
  ctx.filter = `blur(${blur}px) brightness(${light})`;
  ctx.drawImage(src, x + (w - sw * sc) / 2, y + (h - sh * sc) / 2, sw * sc, sh * sc);
  ctx.restore();
}

/** Comme fit_box : la zone utile `box` agrandie (60 % de la hauteur au plus) sur un fond flou de l'image entière. */
export function drawFitBox(ctx: CanvasRenderingContext2D, src: Source, sw: number, sh: number, box: number[] | null,
                           area: number[]) {
  const [ax, ay, aw, ah] = area;
  drawBlurred(ctx, src, sw, sh, area, 40, 0.85);
  const [bx, by, bw, bh] = box ?? [0, 0, 1, 1];
  const fs = Math.min(aw / (bw * sw), ah * 0.6 / (bh * sh));
  const dw = bw * sw * fs, dh = bh * sh * fs, top = Math.max(0, (ah - dh) / 2 - 80);
  ctx.drawImage(src, bx * sw, by * sh, bw * sw, bh * sh, ax + (aw - dw) / 2, ay + top, dw, dh);
}

/** B-roll sur toute l'image de sortie (comme BrollLayer) : cover (recadré plein écran) ou contain (fit_box).
 * Fond noir d'abord : les zones transparentes d'une image PNG ou WebP sont noires, comme au rendu. */
export function drawBroll(ctx: CanvasRenderingContext2D, el: Source, sw: number, sh: number,
                          fit: "cover" | "contain", outW: number, outH: number) {
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, outW, outH);
  if (fit === "cover") {
    const sc = Math.max(outW / sw, outH / sh);
    ctx.drawImage(el, (outW - sw * sc) / 2, (outH - sh * sc) / 2, sw * sc, sh * sc);
  } else drawFitBox(ctx, el, sw, sh, null, [0, 0, outW, outH]);
}

/** Comme compose_game : bande de jeu nette (`frac` de la largeur) sur le même jeu flouté, dans `area`. */
export function drawGame(ctx: CanvasRenderingContext2D, src: Source, sw: number, sh: number, frac: number, x: number,
                         offsetY: number, area: number[]) {
  const [ax, ay, aw, ah] = area;
  drawBlurred(ctx, src, sw, sh, area, 40, 0.85);
  const [[cx, cy, cw, ch], [dx, dy, dw, dh]] = gameRects(sw, sh, frac, x, aw, ah, offsetY);
  ctx.drawImage(src, cx, cy, cw, ch, ax + dx, ay + dy, dw, dh);
}

/** Comme compose_camsplit : webcam sur les `camH` px du haut, jeu recadré (centré sur `gx`) en dessous. */
export function drawCamsplit(ctx: CanvasRenderingContext2D, src: Source, sw: number, sh: number, box: number[],
                             camH: number, gx: number, outW: number, outH: number) {
  const [x, y, w, h] = camRect(box, sw, sh, outW, camH);
  ctx.drawImage(src, x, y, w, h, 0, 0, outW, camH);
  const [gx0, gy0, gw, gh] = gameRect(sw, sh, gx, outW, outH - camH);
  ctx.drawImage(src, gx0, gy0, gw, gh, 0, camH, outW, outH - camH);
}

/** Comme paint : fond flou (ou noir), bandeau titre s'il y en a un, puis les zones dans l'ordre (la dernière devant). */
export function drawScene(ctx: CanvasRenderingContext2D, src: Source, sw: number, sh: number, sc: Scene, band: number[] | null) {
  if (sc.blur) drawBlurred(ctx, src, sw, sh, sc.blur, 40, 0.85);
  if (band) drawBlurred(ctx, src, sw, sh, band, 32, 0.6);   // band_background
  for (const p of sc.placements) ctx.drawImage(src, p.src[0], p.src[1], p.src[2], p.src[3], p.dst[0], p.dst[1], p.dst[2], p.dst[3]);
}

/** Comme paint_overlays : rectangle de la source, recadré au format de la destination, collé par-dessus. */
export function drawOverlays(ctx: CanvasRenderingContext2D, src: Source, sw: number, sh: number, overlays: Overlay[]) {
  for (const o of overlays) {
    const [x, y, w, h] = coverRect(normRect(o.src, sw, sh), o.dst[2] / o.dst[3]);
    ctx.drawImage(src, x, y, w, h, o.dst[0], o.dst[1], o.dst[2], o.dst[3]);
  }
}
