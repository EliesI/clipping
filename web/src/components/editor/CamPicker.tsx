"use client";
// Zone de la webcam dessinée à la main sur une image de la vidéo source (au temps courant) : cadre déplaçable,
// redimensionnable par ses coins, au clavier avec les flèches (Maj : redimensionner). Coordonnées en pixels source.
// Zoom (boutons, Ctrl + molette) pour cadrer finement une petite webcam : l'image agrandie défile, centrée sur le cadre.
import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { ZoomIn, ZoomOut } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { BACKEND } from "@/lib/api";

const MIN = 40;          // comme MIN_CAM_PX du moteur
const VIEW_W = 640;      // largeur d'affichage de l'image source (sans zoom)
const ZOOM_MIN = 1, ZOOM_MAX = 4, ZOOM_STEP = 0.5;

interface Props {
  open: boolean; videoId: number; time: number; width: number; height: number; initial: number[] | null;
  onApply: (box: number[], allClips: boolean) => void; onNone: (allClips: boolean) => void; onClose: () => void;
  /** Retour à la zone de la vidéo (détectée) et au cadrage du modèle ; absent si rien n'a été choisi dans le montage. */
  onReset?: () => void;
}

export function defaultBox(w: number, h: number): number[] {
  return [Math.round(w * 0.04), Math.round(h * 0.06), Math.round(w * 0.24), Math.round(h * 0.24)];
}

/** Cadre borné à l'image et à la taille minimale. */
export function clampBox([x, y, bw, bh]: number[], w: number, h: number): number[] {
  bw = Math.round(Math.min(Math.max(bw, MIN), w));
  bh = Math.round(Math.min(Math.max(bh, MIN), h));
  return [Math.round(Math.min(Math.max(x, 0), w - bw)), Math.round(Math.min(Math.max(y, 0), h - bh)), bw, bh];
}

export default function CamPicker({ open, videoId, time: atOpen, width, height, initial, onApply, onNone, onClose, onReset }: Props) {
  // image figée à l'ouverture : la lecture qui continue derrière ne recharge pas la vidéo
  const [time] = useState(atOpen);
  const t = useTranslations("editor.cam");
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [box, setBox] = useState<number[]>(() => clampBox(initial && initial.length === 4 ? initial : defaultBox(width, height), width, height));
  const [all, setAll] = useState(true);
  const [drag, setDrag] = useState<{ mode: "move" | "resize"; sx: number; sy: number; start: number[] } | null>(null);
  const [zoom, setZoomState] = useState(1);
  const viewport = useRef<HTMLDivElement>(null);
  const baseH = Math.round(height * VIEW_W / width);
  const scale = VIEW_W * zoom / width, viewW = Math.round(VIEW_W * zoom), viewH = Math.round(height * scale);
  const setZoom = (z: number) => setZoomState(Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.round(z / ZOOM_STEP) * ZOOM_STEP)));

  // image de la source au temps courant ; redessinée à chaque zoom, à la résolution affichée
  const video = useRef<HTMLVideoElement | null>(null);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    if (!open) return;
    const v = document.createElement("video");
    v.src = `${BACKEND}/videos/${videoId}/source`;
    v.muted = true; v.preload = "auto"; v.crossOrigin = "anonymous";
    v.addEventListener("loadeddata", () => { v.currentTime = time; });
    v.addEventListener("seeked", () => setReady(true));
    video.current = v;
    return () => { video.current = null; v.removeAttribute("src"); v.load(); };
  }, [open, videoId, time]);
  useEffect(() => {
    if (ready && video.current) canvasRef.current?.getContext("2d")?.drawImage(video.current, 0, 0, viewW, viewH);
  }, [ready, viewW, viewH]);

  // zoom : la vue se recentre sur le cadre
  const boxRef = useRef(box);
  useEffect(() => { boxRef.current = box; }, [box]);
  useLayoutEffect(() => {
    const vp = viewport.current;
    if (!vp) return;
    const [x, y, bw, bh] = boxRef.current, sc = VIEW_W * zoom / width;
    vp.scrollLeft = (x + bw / 2) * sc - vp.clientWidth / 2;
    vp.scrollTop = (y + bh / 2) * sc - vp.clientHeight / 2;
  }, [zoom, width]);
  // Ctrl + molette : zoom (écouteur non passif, pour empêcher le zoom de la page)
  useEffect(() => {
    const vp = viewport.current;
    if (!vp) return;
    const wheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      setZoomState((z) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, z + (e.deltaY < 0 ? ZOOM_STEP : -ZOOM_STEP))));
    };
    vp.addEventListener("wheel", wheel, { passive: false });
    return () => vp.removeEventListener("wheel", wheel);
  }, [open]);

  const begin = (mode: "move" | "resize") => (e: ReactPointerEvent) => {
    e.preventDefault(); e.stopPropagation();
    (e.target as Element).setPointerCapture?.(e.pointerId);
    setDrag({ mode, sx: e.clientX, sy: e.clientY, start: box });
  };
  const move = (e: ReactPointerEvent) => {
    const d = drag;
    if (!d) return;
    const dx = (e.clientX - d.sx) / scale, dy = (e.clientY - d.sy) / scale;
    const [x, y, bw, bh] = d.start;
    setBox(clampBox(d.mode === "move" ? [x + dx, y + dy, bw, bh] : [x, y, bw + dx, bh + dy], width, height));
  };
  const onKey = (e: React.KeyboardEvent) => {
    const step = Math.max(1, Math.round(8 / zoom)), [x, y, bw, bh] = box;   // plus fin quand on zoome
    const dirs: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    const d = dirs[e.key];
    if (!d) return;
    e.preventDefault();
    setBox(clampBox(e.shiftKey ? [x, y, bw + d[0], bh + d[1]] : [x + d[0], y + d[1], bw, bh], width, height));
  };

  const [x, y, bw, bh] = box;
  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="ed-cam-dialog" closeLabel={t("cancel")}>
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>{t("help")}</DialogDescription>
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
        <div ref={viewport} className="ed-cam-viewport" style={{ maxWidth: VIEW_W, height: baseH }}>
        <div className="ed-cam-stage" style={{ width: viewW, height: viewH }} onPointerMove={move}
             onPointerUp={() => setDrag(null)}>
          <canvas ref={canvasRef} width={viewW} height={viewH} />
          <div role="group" tabIndex={0} aria-label={`${t("title")} : ${x}, ${y}, ${bw}×${bh}`}
               className="ed-cam-box" onKeyDown={onKey} onPointerDown={begin("move")}
               style={{ left: x * scale, top: y * scale, width: bw * scale, height: bh * scale }}>
            <span className="ed-cam-handle" onPointerDown={begin("resize")} />
          </div>
        </div>
        </div>
        <label className="ed-cam-all">
          <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> {t("allClips")}
        </label>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>{t("cancel")}</Button>
          {onReset && <Button variant="outline" onClick={onReset}>{t("reset")}</Button>}
          <Button variant="outline" onClick={() => onNone(all)}>{t("none")}</Button>
          <Button onClick={() => onApply(box, all)}>{t("apply")}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
