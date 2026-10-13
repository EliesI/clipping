"use client";
// Rectangle choisi à la main sur une image de la vidéo source (au temps courant) : zone de la webcam, source d'une zone
// de la mise en page ou d'une incrustation. Cadre déplaçable, redimensionnable par son coin, au clavier avec les
// flèches (Maj : redimensionner). Coordonnées en pixels source ; format verrouillé ou libre.
// Zoom (boutons, Ctrl + molette) pour cadrer finement une petite webcam : l'image agrandie défile, centrée sur le cadre.
// À 100 % l'image tient entière dans la fenêtre ; zoomée, on la fait glisser (ou molette) : jamais de barre de défilement.
// Le cadre garde le format de la zone webcam du rendu et montre exactement ce qui sera rendu (cam_rect en prend une
// partie centrée à ce format, rentrée de 1 % : la zone enregistrée est élargie d'autant).
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { ZoomIn, ZoomOut } from "lucide-react";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { BACKEND } from "@/lib/api";
import { camRect } from "@/lib/framing";
import { toNorm } from "@/lib/zones";

const MIN = 40;          // comme MIN_CAM_PX du moteur
const MIN_SRC = 16;      // source d'une zone
const VIEW_W = 640;      // largeur d'affichage maximale de l'image source (sans zoom)
const VIEW_VH = 0.6;     // hauteur maximale de la vue (part de la fenêtre)
const ZOOM_MIN = 1, ZOOM_MAX = 4, ZOOM_STEP = 0.5;
const OUT_W = 1080, INSET = 0.01;   // comme cam_rect

interface Props {
  open: boolean; videoId: number; time: number; width: number; height: number; initial: number[] | null;
  /** Hauteur (px de sortie) de la zone webcam du modèle : fixe le format du cadre. */
  camH?: number;
  onApply: (box: number[], allClips: boolean) => void; onNone: (allClips: boolean) => void; onClose: () => void;
  /** Retour à la zone de la vidéo (détectée) et au cadrage du modèle ; absent si rien n'a été choisi dans le montage. */
  onReset?: () => void;
}

export function defaultBox(w: number, h: number, aspect = 16 / 9): number[] {
  const bw = Math.round(w * 0.24);
  return [Math.round(w * 0.04), Math.round(h * 0.06), bw, Math.round(bw / aspect)];
}

/** Zone réellement rendue pour une zone enregistrée (ce que le cadre affiche). */
export function shownBox(box: number[], w: number, h: number, camH: number): number[] {
  return camRect(box, w, h, OUT_W, camH);
}

/** Zone à enregistrer pour que le rendu montre exactement `rect` : élargie du retrait de cam_rect, bornée à l'image. */
export function storedBox(rect: number[], w: number, h: number, camH = 608): number[] {
  const [x, y, bw, bh] = rect;
  let sw = Math.min(w, Math.round(bw / (1 - 2 * INSET))), sh = Math.min(h, Math.round(bh / (1 - 2 * INSET)));
  let sx = Math.round(x - (sw - bw) / 2), sy = Math.round(y - (sh - bh) / 2);
  // arrondis de cam_rect : quelques corrections au pixel près
  for (let k = 0; k < 4; k++) {
    sx = Math.min(Math.max(0, sx), w - sw); sy = Math.min(Math.max(0, sy), h - sh);
    const [rx, ry, rw, rh] = camRect([sx, sy, sw, sh], w, h, OUT_W, camH);
    if (rx === x && ry === y && rw === bw && rh === bh) break;
    sw = Math.min(w, sw + bw - rw); sh = Math.min(h, sh + bh - rh);
    sx += x - rx; sy += y - ry;
  }
  sx = Math.min(Math.max(0, sx), w - sw); sy = Math.min(Math.max(0, sy), h - sh);
  return [sx, sy, sw, sh];
}

/** Cadre borné à l'image et à la taille minimale. */
export function clampBox([x, y, bw, bh]: number[], w: number, h: number, min = MIN): number[] {
  bw = Math.round(Math.min(Math.max(bw, min), w));
  bh = Math.round(Math.min(Math.max(bh, min), h));
  return [Math.round(Math.min(Math.max(x, 0), w - bw)), Math.round(Math.min(Math.max(y, 0), h - bh)), bw, bh];
}

/** Cadre redimensionné par son coin bas droit, dans l'image : au format `aspect` (agrandi de `dx` en largeur), ou
 *  libre (`aspect` null : `dx`, `dy` séparément). */
export function resizeBox([x, y, bw, bh]: number[], dx: number, dy: number, aspect: number | null, w: number, h: number,
                          min = MIN): number[] {
  if (!aspect)
    return [x, y, Math.round(Math.min(w - x, Math.max(min, bw + dx))), Math.round(Math.min(h - y, Math.max(min, bh + dy)))];
  const nw = Math.min(w - x, (h - y) * aspect, Math.max(min * Math.max(1, aspect), bw + dx));
  return [x, y, Math.round(nw), Math.round(nw / aspect)];
}

/** Cadre de départ d'une source libre : le tiers central de l'image. */
export const centerBox = (w: number, h: number) => [Math.round(w / 3), Math.round(h / 3), Math.round(w / 3), Math.round(h / 3)];

/** Cadre de départ au format `aspect` : `initial` (pixels source) recadré au centre, sinon le plus grand cadre centré. */
export function aspectBox(initial: number[] | null, aspect: number, w: number, h: number): number[] {
  const [x, y, bw, bh] = initial ?? [0, 0, w, h];
  const cw = Math.min(bw, bh * aspect), ch = cw / aspect;
  return clampBox([x + (bw - cw) / 2, y + (bh - ch) / 2, cw, ch], w, h, MIN_SRC);
}

interface PickerProps {
  videoId: number; time: number; width: number; height: number;
  /** Image importée (adresse) à la place de l'image de la vidéo ; `width` × `height` : sa taille. */
  image?: string;
  /** Cadre de départ (pixels source, déjà au bon format). */
  start: number[];
  /** Format verrouillé (largeur / hauteur), ou null : libre. */
  aspect: number | null; min: number;
  title: string; help: string; resultLabel: string;
  /** Rectangle source montré dans l'aperçu du résultat, pour le cadre affiché. */
  result: (box: number[]) => number[];
  /** Champs sous l'image et boutons du pied de la fenêtre, pour le cadre affiché. */
  extra?: ReactNode; footer: (box: number[]) => ReactNode;
  onClose: () => void;
}

/** Fenêtre de choix d'un rectangle sur l'image source, en grand (zoom, clavier). */
function RectPicker({ videoId, image, time: atOpen, width, height, start, aspect, min, title, help, resultLabel, result, extra,
  footer, onClose }: PickerProps) {
  // image figée à l'ouverture : la lecture qui continue derrière ne recharge pas la vidéo
  const [time] = useState(atOpen);
  const t = useTranslations("editor.cam");
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [box, setBox] = useState<number[]>(start);
  const resultRef = useRef<HTMLCanvasElement>(null);
  const [drag, setDrag] = useState<{ mode: "move" | "resize" | "pan"; sx: number; sy: number; start: number[] } | null>(null);
  const [zoom, setZoomState] = useState(1);
  const viewport = useRef<HTMLDivElement>(null);
  // largeur de l'image à 100 % : la place disponible (largeur de la vue, hauteur bornée), sans débordement
  const [fit, setFit] = useState(VIEW_W);
  const baseH = Math.round(height * fit / width);
  const scale = fit * zoom / width, viewW = Math.round(fit * zoom), viewH = Math.round(height * scale);
  const setZoom = (z: number) => setZoomState(Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.round(z / ZOOM_STEP) * ZOOM_STEP)));
  // aperçu du résultat : 360 px sur le grand côté
  const shape = aspect ?? box[2] / box[3];
  const resW = shape >= 1 ? 360 : Math.round(360 * shape), resH = shape >= 1 ? Math.round(360 / shape) : 360;

  // image de la source au temps courant (ou image importée) ; redessinée à chaque zoom, à la résolution affichée
  const video = useRef<HTMLVideoElement | HTMLImageElement | null>(null);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    if (image) {
      const img = new Image();
      img.crossOrigin = "anonymous";
      img.onload = () => setReady(true);
      img.src = image;
      video.current = img;
      return () => { video.current = null; img.onload = null; };
    }
    const v = document.createElement("video");
    v.src = `${BACKEND}/videos/${videoId}/source`;
    v.muted = true; v.preload = "auto"; v.crossOrigin = "anonymous";
    v.addEventListener("loadeddata", () => { v.currentTime = time; });
    v.addEventListener("seeked", () => setReady(true));
    video.current = v;
    return () => { video.current = null; v.removeAttribute("src"); v.load(); };
  }, [videoId, time, image]);
  useEffect(() => {
    if (ready && video.current) canvasRef.current?.getContext("2d")?.drawImage(video.current, 0, 0, viewW, viewH);
  }, [ready, viewW, viewH]);
  // aperçu du rectangle tel qu'il sera rendu
  useEffect(() => {
    const v = video.current, c = resultRef.current;
    if (!ready || !v || !c) return;
    const [rx, ry, rw, rh] = result(box);
    c.getContext("2d")?.drawImage(v, rx, ry, rw, rh, 0, 0, c.width, c.height);
  }, [ready, box, result, resW, resH]);

  // zoom : la vue se recentre sur le cadre
  const boxRef = useRef(box);
  useEffect(() => { boxRef.current = box; }, [box]);
  useLayoutEffect(() => {
    const vp = viewport.current;
    if (!vp) return;
    const [x, y, bw, bh] = boxRef.current, sc = fit * zoom / width;
    vp.scrollLeft = (x + bw / 2) * sc - vp.clientWidth / 2;
    vp.scrollTop = (y + bh / 2) * sc - vp.clientHeight / 2;
  }, [zoom, width, fit]);
  // Ctrl + molette : zoom. Écouteur non passif (pour empêcher le zoom de la page), posé quand la zone apparaît :
  // la fenêtre est montée après l'éditeur, un effet la trouverait encore absente.
  const viewportRef = useCallback((el: HTMLDivElement | null) => {
    viewport.current = el;
    if (!el) return;
    const wheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      setZoomState((z) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, z + (e.deltaY < 0 ? ZOOM_STEP : -ZOOM_STEP))));
    };
    el.addEventListener("wheel", wheel, { passive: false });
    const measure = () => setFit(Math.max(1, Math.floor(Math.min(VIEW_W, el.clientWidth,
      window.innerHeight * VIEW_VH * width / height))));
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    window.addEventListener("resize", measure);
    return () => { el.removeEventListener("wheel", wheel); ro.disconnect(); window.removeEventListener("resize", measure); };
  }, [width, height]);
  // format verrouillé : un seul écart fait la taille (le plus grand en glissant)
  const resized = (b: number[], dx: number, dy: number, key = false) =>
    resizeBox(b, aspect ? (key ? dx || dy * aspect : Math.max(dx, dy * aspect)) : dx, dy, aspect, width, height, min);

  const begin = (mode: "move" | "resize") => (e: ReactPointerEvent) => {
    e.preventDefault(); e.stopPropagation();
    (e.target as Element).setPointerCapture?.(e.pointerId);
    setDrag({ mode, sx: e.clientX, sy: e.clientY, start: box });
  };
  // glisser l'image (hors du cadre) : déplace la vue zoomée
  const pan = (e: ReactPointerEvent) => {
    const vp = viewport.current;
    if (!vp || zoom <= 1) return;
    e.preventDefault();
    (e.currentTarget as Element).setPointerCapture?.(e.pointerId);
    setDrag({ mode: "pan", sx: e.clientX, sy: e.clientY, start: [vp.scrollLeft, vp.scrollTop] });
  };
  const move = (e: ReactPointerEvent) => {
    const d = drag;
    if (!d) return;
    if (d.mode === "pan") {
      const vp = viewport.current;
      if (vp) { vp.scrollLeft = d.start[0] - (e.clientX - d.sx); vp.scrollTop = d.start[1] - (e.clientY - d.sy); }
      return;
    }
    const dx = (e.clientX - d.sx) / scale, dy = (e.clientY - d.sy) / scale;
    const [x, y, bw, bh] = d.start;
    setBox(d.mode === "move" ? clampBox([x + dx, y + dy, bw, bh], width, height, min) : resized(d.start, dx, dy));
  };
  const onKey = (e: React.KeyboardEvent) => {
    const step = Math.max(1, Math.round(8 / zoom)), [x, y, bw, bh] = box;   // plus fin quand on zoome
    const dirs: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    const d = dirs[e.key];
    if (!d) return;
    e.preventDefault();
    setBox(e.shiftKey ? resized(box, d[0], d[1], true) : clampBox([x + d[0], y + d[1], bw, bh], width, height, min));
  };

  const [x, y, bw, bh] = box;
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="ed-cam-dialog" closeLabel={t("cancel")}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{help}</DialogDescription>
        </DialogHeader>
        <div className="ed-cam-zoom" role="group" aria-label={t("zoom")}>
          <Button type="button" variant="outline" size="icon" aria-label={t("zoomOut")} disabled={zoom <= ZOOM_MIN}
                  onClick={() => setZoom(zoom - ZOOM_STEP)}><ZoomOut aria-hidden="true" /></Button>
          <input type="range" className="ed-range" min={ZOOM_MIN} max={ZOOM_MAX} step={ZOOM_STEP} value={zoom}
                 aria-label={t("zoom")} onChange={(e) => setZoom(Number(e.target.value))} />
          <Button type="button" variant="outline" size="icon" aria-label={t("zoomIn")} disabled={zoom >= ZOOM_MAX}
                  onClick={() => setZoom(zoom + ZOOM_STEP)}><ZoomIn aria-hidden="true" /></Button>
          <span className="ed-cam-zoom-value">{t("zoomValue", { pct: Math.round(zoom * 100) })}</span>
          <span className="muted">{t("zoomHelp")}</span>
        </div>
        <div className="ed-cam-body">
        <div ref={viewportRef} className="ed-cam-viewport" style={{ maxWidth: VIEW_W, height: baseH }}>
        <div className="ed-cam-stage" data-pan={zoom > 1 ? (drag?.mode === "pan" ? "on" : "") : undefined}
             style={{ width: viewW, height: viewH }} onPointerDown={pan} onPointerMove={move}
             onPointerUp={() => setDrag(null)}>
          <canvas ref={canvasRef} width={viewW} height={viewH} />
          <div role="group" tabIndex={0} aria-label={`${title} : ${x}, ${y}, ${bw}×${bh}`}
               className="ed-cam-box" onKeyDown={onKey} onPointerDown={begin("move")}
               style={{ left: x * scale, top: y * scale, width: bw * scale, height: bh * scale }}>
            <span className="ed-cam-handle" onPointerDown={begin("resize")} />
          </div>
        </div>
        </div>
        <figure className="ed-reframe-result">
          <canvas ref={resultRef} className="ed-cam-result" width={resW} height={resH} role="img" aria-label={resultLabel}
                  style={shape < 1 ? { width: Math.round(180 * shape) } : undefined} />
          <figcaption>{resultLabel}</figcaption>
        </figure>
        </div>
        {extra}
        <DialogFooter>{footer(box)}</DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function CamPicker({ open, videoId, time, width, height, initial, camH = 608, onApply, onNone, onClose, onReset }: Props) {
  const t = useTranslations("editor.cam");
  const aspect = OUT_W / camH;
  const [all, setAll] = useState(true);
  // cadre affiché = zone rendue, au format de la zone webcam
  const [start] = useState(() => clampBox(initial && initial.length === 4
    ? shownBox(initial, width, height, camH) : defaultBox(width, height, aspect), width, height));
  const result = useCallback((box: number[]) => camRect(storedBox(box, width, height, camH), width, height, OUT_W, camH),
    [width, height, camH]);
  if (!open) return null;
  return (
    <RectPicker videoId={videoId} time={time} width={width} height={height} start={start} aspect={aspect} min={MIN}
                title={t("title")} help={t("help")} resultLabel={t("result")} result={result} onClose={onClose}
                extra={(
                  <label className="ed-cam-all">
                    <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> {t("allClips")}
                  </label>
                )}
                footer={(box) => (<>
                  <Button variant="ghost" onClick={onClose}>{t("cancel")}</Button>
                  {onReset && <Button variant="outline" onClick={onReset}>{t("reset")}</Button>}
                  <Button variant="outline" onClick={() => onNone(all)}>{t("none")}</Button>
                  <Button onClick={() => onApply(storedBox(box, width, height, camH), all)}>{t("apply")}</Button>
                </>)} />
  );
}

const same = (b: number[]) => b;

/** Source d'une zone (format de sa destination) ou d'une incrustation (libre), rendue normalisée. */
export function SourcePicker({ videoId, image, time, width, height, initial, aspect, fresh, onApply, onClose }: {
  videoId: number; time: number; width: number; height: number;
  /** Incrustation d'une image importée : on rogne cette image (adresse ; `width` × `height` : sa taille). */
  image?: string;
  /** Source actuelle (pixels source) ; null : tiers central de l'image. */
  initial: number[] | null; aspect: number | null;
  /** Nouvelle incrustation (titre de la fenêtre). */
  fresh?: boolean;
  onApply: (src: number[]) => void; onClose: () => void }) {
  const t = useTranslations("editor.source");
  const [start] = useState(() => aspect ? aspectBox(initial, aspect, width, height)
    : clampBox(initial ?? centerBox(width, height), width, height, MIN_SRC));
  return (
    <RectPicker videoId={videoId} image={image} time={time} width={width} height={height} start={start} aspect={aspect}
                min={Math.min(MIN_SRC, width, height)}
                title={image ? t("titleImage") : fresh ? t("titleNew") : t("title")}
                help={image ? t("helpImage") : aspect ? t("help") : t("helpFree")} resultLabel={t("result")}
                result={same} onClose={onClose}
                footer={(box) => (<>
                  <Button variant="ghost" onClick={onClose}>{t("cancel")}</Button>
                  <Button onClick={() => onApply(toNorm(box, width, height))}>{t("apply")}</Button>
                </>)} />
  );
}
