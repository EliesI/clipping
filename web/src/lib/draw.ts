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
                             camH: number, gx: number, outW: number, outH: number, sharp = 0) {
  drawSharp(ctx, src, sw, sh, camRect(box, sw, sh, outW, camH), [0, 0, outW, camH], sharp);
  const [gx0, gy0, gw, gh] = gameRect(sw, sh, gx, outW, outH - camH);
  ctx.drawImage(src, gx0, gy0, gw, gh, 0, camH, outW, outH - camH);
}

/** Comme paint : fond flou (ou noir), bandeau titre s'il y en a un, puis les zones dans l'ordre (la dernière devant). */
export function drawScene(ctx: CanvasRenderingContext2D, src: Source, sw: number, sh: number, sc: Scene, band: number[] | null) {
  if (sc.blur) drawBlurred(ctx, src, sw, sh, sc.blur, 40, 0.85);
  if (band) drawBlurred(ctx, src, sw, sh, band, 32, 0.6);   // band_background
  for (const p of sc.placements) drawSharp(ctx, src, sw, sh, p.src, p.dst, p.sharp);
}

/** Opacité d'une incrustation à l'instant source `t` (comme overlay_alpha) : 0 hors de sa plage, fondu linéaire
 *  d'entrée et de sortie de `fade` s (au plus la moitié de sa durée). */
export function overlayAlpha(o: Pick<Overlay, "start" | "end" | "fade">, t: number): number {
  if (!(o.start - 1e-6 <= t && t < o.end - 1e-6)) return 0;
  const fade = Math.min(o.fade || 0, (o.end - o.start) / 2);
  if (fade <= 0) return 1;
  return Math.max(0, Math.min(1, (t - o.start) / fade, (o.end - t) / fade));
}

/** Comme paint_overlays : rectangle de la source, ou d'une image importée (`image(asset)`, transparence comprise),
 *  recadré au format de la destination, collé par-dessus avec son fondu. Une image pas encore chargée est sautée. */
export function drawOverlays(ctx: CanvasRenderingContext2D, src: Source, sw: number, sh: number, overlays: Overlay[],
                             t: number, image?: (asset: string) => HTMLImageElement | null | undefined) {
  for (const o of overlays) {
    const a = overlayAlpha(o, t);
    if (a <= 0) continue;
    let el: Source = src, w = sw, h = sh;
    if (o.asset) {
      const img = image?.(o.asset);
      if (!img || !img.naturalWidth) continue;
      el = img; w = img.naturalWidth; h = img.naturalHeight;
    }
    const [x, y, cw, ch] = coverRect(normRect(o.src ?? FULL, w, h), o.dst[2] / o.dst[3]);
    ctx.globalAlpha = a;
    ctx.drawImage(el, x, y, cw, ch, o.dst[0], o.dst[1], o.dst[2], o.dst[3]);
    ctx.globalAlpha = 1;
  }
}

const FULL = [0, 0, 1, 1];

// ---- netteté de la webcam (comme sharpen : masque flou 5×5, img + amount × (img − flou)) ----

/** Noyau 5×5 du masque flou : (1 + amount)·δ − amount·G, G le flou gaussien 5×5 d'OpenCV (sigma 0 : 1 4 6 4 1 / 16). */
export function sharpKernel(amount: number): number[] {
  const g = [1, 4, 6, 4, 1].map((v) => v / 16);
  const k: number[] = [];
  for (let i = 0; i < 5; i++) for (let j = 0; j < 5; j++) k.push(-amount * g[i] * g[j] + (i === 2 && j === 2 ? 1 + amount : 0));
  return k;
}

let urlFilters: boolean | null = null;
/** Filtres SVG (`ctx.filter = "url(#…)"`) pris en charge par le canvas ? (Safari : non.) Forçable pour les tests. */
export function canvasUrlFilters(force?: boolean | null): boolean {
  if (force !== undefined) { urlFilters = force; slow = 0; return !!force; }
  if (urlFilters === null) {
    try {
      const c = typeof document === "undefined" ? null : document.createElement("canvas").getContext("2d");
      if (c && "filter" in c) { c.filter = "url(#x)"; urlFilters = c.filter === "url(#x)"; }
      else urlFilters = false;
    } catch { urlFilters = false; }
  }
  return urlFilters;
}

/** Filtre de netteté `amount` à poser sur le contexte (élément SVG caché ajouté à la page au premier usage), ou null
 *  si le navigateur ne le prend pas en charge : l'image est alors dessinée sans netteté. */
export function sharpFilter(amount: number): string | null {
  if (amount <= 0 || slow >= SLOW_FRAMES || !canvasUrlFilters()) return null;
  const id = `clipy-sharp-${Math.round(amount * 100)}`;
  if (typeof document !== "undefined" && !document.getElementById(id)) {
    const ns = "http://www.w3.org/2000/svg";
    let svg: Element | null = document.getElementById("clipy-filters");
    if (!svg) {
      svg = document.createElementNS(ns, "svg");
      svg.id = "clipy-filters";
      svg.setAttribute("aria-hidden", "true");
      svg.setAttribute("width", "0"); svg.setAttribute("height", "0");
      svg.setAttribute("style", "position:absolute;width:0;height:0;overflow:hidden");
      document.body.appendChild(svg);
    }
    const f = document.createElementNS(ns, "filter");
    f.id = id;
    f.setAttribute("color-interpolation-filters", "sRGB");
    const m = document.createElementNS(ns, "feConvolveMatrix");
    m.setAttribute("order", "5");
    m.setAttribute("kernelMatrix", sharpKernel(amount).map((v) => +v.toFixed(6)).join(" "));
    m.setAttribute("divisor", "1");
    m.setAttribute("edgeMode", "duplicate");
    m.setAttribute("preserveAlpha", "true");
    f.appendChild(m);
    svg.appendChild(f);
  }
  return `url(#${id})`;
}

// lecture fluide d'abord : si la netteté coûte trop cher à dessiner plusieurs images de suite, elle est abandonnée
const SLOW_MS = 12, SLOW_FRAMES = 5;
let slow = 0;

/** Rectangle `s` de la source collé sur `d`, avec la netteté `sharp` si le navigateur la permet. La source est prise
 *  avec 3 px de marge (bornés à l'image) et le dessin limité à `d` : les bords de la zone ne sont pas surlignés. */
function drawSharp(ctx: CanvasRenderingContext2D, src: Source, sw: number, sh: number, s: number[], d: number[], sharp: number) {
  const filter = sharp > 0 ? sharpFilter(sharp) : null;
  if (!filter) { ctx.drawImage(src, s[0], s[1], s[2], s[3], d[0], d[1], d[2], d[3]); return; }
  const kx = s[2] / d[2], ky = s[3] / d[3];
  const x0 = Math.max(0, s[0] - 3 * kx), y0 = Math.max(0, s[1] - 3 * ky);
  const x1 = Math.min(sw, s[0] + s[2] + 3 * kx), y1 = Math.min(sh, s[1] + s[3] + 3 * ky);
  const t0 = performance.now();
  ctx.save();
  ctx.beginPath(); ctx.rect(d[0], d[1], d[2], d[3]); ctx.clip();
  ctx.filter = filter;
  ctx.drawImage(src, x0, y0, x1 - x0, y1 - y0, d[0] - (s[0] - x0) / kx, d[1] - (s[1] - y0) / ky, (x1 - x0) / kx, (y1 - y0) / ky);
  ctx.restore();
  slow = performance.now() - t0 > SLOW_MS ? slow + 1 : 0;
}
