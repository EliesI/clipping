// Dessins de l'aperçu sur le canvas 1080×1920, avec les mêmes règles que le moteur de rendu.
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
