"use client";
// Fenêtre de recadrage (double-clic sur l'aperçu, touche X) : l'image source entière avec les cadres montés à
// l'image, à déplacer et redimensionner à la souris ou au clavier (flèches, Maj : taille), la mise en page du segment
// et le résultat en direct. Les cadres affichés sont ceux du moteur (composeAt), après bornage.
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { BACKEND } from "@/lib/api";
import { composeAt, drawComposed, type Composed } from "@/lib/compose";
import { fmtTime } from "@/lib/panels";
import { clearReframe, fieldsFromRects, sameLayout, updateTargets, withLayout, type Target } from "@/lib/reframe";
import type { EditorData, FramingSegment, Layout, Montage } from "@/lib/types";
import { Crosshair } from "lucide-react";
import LayoutIcon from "./LayoutIcon";

/** Mises en page proposées : avec le recadrage manuel, « une personne à gauche / à droite » et « deux personnes »
 * ne sont qu'un seul et même plein cadre (S1 et DUO restent lus dans les anciens montages, affichés comme S0). */
export const LAYOUT_CHOICES: (Layout | null)[] = [null, "S0", "STACK", "FIT", "GAME"];

interface Props {
  data: EditorData; montage: Montage; target: Target; time: number; band: number;
  onApply: (framing: Montage["framing"]) => void; onClose: () => void;
  /** Mise en page webcam + jeu : ouvre la fenêtre de la zone webcam. */
  onCamZone: () => void;
}

type Drag = { j: number; mode: "move" | "resize"; sx: number; sy: number; start: number[][] };

/** Cadres déplacés ou agrandis (coin bas droit, proportions gardées) ; en mode jeu, seulement à l'horizontale. */
function moved(c: Composed, start: number[][], j: number, mode: "move" | "resize", dx: number, dy: number,
               w: number, h: number): number[][] {
  const inside = ([x, y, rw, rh]: number[]) =>   // borné à l'image : le cadre ne « colle » pas au bord
    [Math.min(Math.max(x, 0), w - rw), Math.min(Math.max(y, 0), h - rh), rw, rh];
  return start.map((r, i) => {
    if (i !== j) return r;
    const [x, y, rw, rh] = r;
    if (mode === "move") return inside(c.mode === "game" || c.mode === "camsplit" ? [x + dx, y, rw, rh] : [x + dx, y + dy, rw, rh]);
    const min = c.mode === "stack" ? 0.1 * w : 0.2 * h * rw / rh;
    const max = Math.min(w - x, (h - y) * rw / rh);
    const nw = Math.min(max, Math.max(min, rw + Math.max(dx, dy * rw / rh)));
    return [x, y, nw, nw * rh / rw];
  });
}

const editable = (c: Composed, j: number) =>
  c.mode === "single" || c.mode === "stack" || c.mode === "game" || (c.mode === "camsplit" && j === 1);
const resizable = (c: Composed) => c.mode === "single" || c.mode === "stack";

export default function ReframeDialog({ data, montage, target, time, band, onApply, onClose, onCamZone }: Props) {
  const t = useTranslations("editor.reframe");
  const tl = useTranslations("editor.inspector.layoutOptions");
  const locale = useLocale();
  const w = data.video.width, h = data.video.height;
  // image figée : l'instant demandé s'il tombe dans le segment, sinon son début
  const [at] = useState(() => (time >= target.seg.start && time < target.seg.end ? time : target.seg.start + 0.01));
  const [draft, setDraft] = useState<FramingSegment>(target.seg);
  const shown = useMemo(() => ({ ...montage, framing: updateTargets(montage, [target], () => draft) }), [montage, target, draft]);
  const composed = useMemo(() => composeAt(data, shown, at, band), [data, shown, at, band]);

  const video = useRef<HTMLVideoElement | null>(null);
  const [ready, setReady] = useState(false);
  const srcCanvas = useRef<HTMLCanvasElement>(null);
  const outCanvas = useRef<HTMLCanvasElement>(null);
  const stage = useRef<HTMLDivElement>(null);
  const [viewW, setViewW] = useState(560);
  const scale = viewW / w, viewH = Math.round(h * scale);
  const [drag, setDrag] = useState<Drag | null>(null);
  // suivi : un clic sur l'image choisit la personne à garder au centre (calculée à la prochaine analyse)
  const [picking, setPicking] = useState(false);
  const computed = (data.plan?.follows ?? []).some((f) => draft.follow && f[2] === draft.follow[0]
    && f[3] === draft.follow[1] && f[4] === draft.follow[2] && f[0] === draft.start && f[1] === draft.end);

  useEffect(() => {
    const v = document.createElement("video");
    v.src = `${BACKEND}/videos/${data.video.id}/source`;
    v.muted = true; v.preload = "auto"; v.crossOrigin = "anonymous";
    v.addEventListener("loadeddata", () => { v.currentTime = at; });
    v.addEventListener("seeked", () => setReady(true));
    video.current = v;
    return () => { video.current = null; v.removeAttribute("src"); v.load(); };
  }, [data.video.id, at]);

  // largeur réelle de la scène (la fenêtre rétrécit sur un petit écran) : les cadres suivent l'image. Mesurée quand
  // la scène apparaît : la fenêtre est montée après ce composant, un effet la trouverait encore absente.
  const stageRef = useCallback((el: HTMLDivElement | null) => {
    stage.current = el;
    if (!el) return;
    const measure = () => setViewW(el.clientWidth || 560);
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const v = video.current;
    if (!ready || !v) return;
    srcCanvas.current?.getContext("2d")?.drawImage(v, 0, 0, srcCanvas.current.width, srcCanvas.current.height);
    const out = outCanvas.current?.getContext("2d");
    if (out && composed) drawComposed(out, v, data, composed);
  }, [ready, composed, data, viewW]);

  if (!composed) return null;
  const rects = composed.src;
  // déplacer le cadre à la main remplace le suivi
  const apply = (next: number[][]) => setDraft((d) => ({ ...d, ...fieldsFromRects(composed, next, w, h),
    ...(composed.mode === "single" ? { follow: null } : {}) }));
  const pick = (e: React.MouseEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const px = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), py = Math.min(1, Math.max(0, (e.clientY - r.top) / r.height));
    setDraft((d) => ({ ...d, x: null, follow: [Math.round(at * 1000) / 1000, Math.round(px * 1e4) / 1e4, Math.round(py * 1e4) / 1e4],
      ...(d.layout && d.layout !== "S0" && d.layout !== "S1" && d.layout !== "DUO" ? { layout: "S0" as const } : {}) }));
    setPicking(false);
  };

  const begin = (j: number, mode: "move" | "resize") => (e: ReactPointerEvent) => {
    e.preventDefault(); e.stopPropagation();
    (e.target as Element).setPointerCapture?.(e.pointerId);
    setDrag({ j, mode, sx: e.clientX, sy: e.clientY, start: rects });
  };
  const move = (e: ReactPointerEvent) => {
    if (!drag) return;
    apply(moved(composed, drag.start, drag.j, drag.mode, (e.clientX - drag.sx) / scale, (e.clientY - drag.sy) / scale, w, h));
  };
  const onKey = (j: number) => (e: React.KeyboardEvent) => {
    const step = Math.max(4, Math.round(w / 200));
    const dirs: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    const d = dirs[e.key];
    if (!d) return;
    e.preventDefault();
    const mode = e.shiftKey && resizable(composed) ? "resize" : "move";
    apply(moved(composed, rects, j, mode, d[0], d[1], w, h));
  };

  const camsplit = composed.mode === "camsplit";
  const layout = sameLayout(draft.layout ?? null);
  const help = camsplit ? t("helpCam") : composed.mode === "fit" ? t("helpFit") : composed.mode === "game" ? t("helpGame")
    : composed.mode === "stack" ? t("helpStack") : t("helpSingle");
  const empty = !draft.layout && draft.x == null && draft.y == null && draft.zoom == null && !draft.panels && !draft.follow;
  const canFollow = !camsplit && (composed.mode === "single" || composed.mode === "fit" || composed.mode === "game");

  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="ed-reframe-dialog" closeLabel={t("cancel")}>
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>
            {t("range", { from: fmtTime(Math.max(0, target.seg.start - montage.trim.start), locale),
                          to: fmtTime(Math.max(0, target.seg.end - montage.trim.start), locale) })} · {help}
          </DialogDescription>
        </DialogHeader>
        {!camsplit && (
          <div className="ed-layouts" role="radiogroup" aria-label={t("layout")}>
            {LAYOUT_CHOICES.map((l) => (
              <button key={l ?? "auto"} type="button" role="radio" aria-checked={layout === l} className="ed-layout"
                      onClick={() => setDraft((d) => withLayout(data, d, l))}>
                <LayoutIcon layout={l ?? "auto"} className="ed-layout-icon" />
                <span>{tl(l ?? "auto")}</span>
              </button>
            ))}
          </div>
        )}
        <div className="ed-reframe-body">
          <div ref={stageRef} className="ed-cam-stage ed-reframe-stage" onPointerMove={move} onPointerUp={() => setDrag(null)}>
            <canvas ref={srcCanvas} width={viewW} height={viewH} />
            {draft.follow && Math.abs(draft.follow[0] - at) < 0.05 && (
              <span className="ed-follow-dot" style={{ left: draft.follow[1] * viewW, top: draft.follow[2] * viewH }} aria-hidden="true" />
            )}
            {picking && <div className="ed-follow-pick" role="button" tabIndex={0} aria-label={t("followPick")} onClick={pick}
                             onKeyDown={(e) => { if (e.key === "Escape") setPicking(false); }} />}
            {rects.map(([x, y, rw, rh], j) => {
              const style = { left: x * scale, top: y * scale, width: rw * scale, height: rh * scale };
              if (!editable(composed, j))
                return <div key={j} className="ed-reframe-ghost" style={style} aria-hidden="true" />;
              return (
                <div key={j} role="group" tabIndex={0} className="ed-cam-box" style={style} onKeyDown={onKey(j)}
                     onPointerDown={begin(j, "move")}
                     aria-label={t(composed.mode === "stack" ? "panel" : "frame", { n: j + 1 })}>
                  {composed.mode === "stack" && <span className="ed-reframe-num" aria-hidden="true">{j + 1}</span>}
                  {resizable(composed) && <span className="ed-cam-handle" onPointerDown={begin(j, "resize")} />}
                </div>
              );
            })}
          </div>
          <figure className="ed-reframe-result">
            <canvas ref={outCanvas} width={1080} height={1920} role="img" aria-label={t("result")} />
            <figcaption>{t("result")}</figcaption>
          </figure>
        </div>
        {camsplit && <Button type="button" variant="outline" size="sm" onClick={onCamZone}>{t("camZone")}</Button>}
        {canFollow && (
          <div className="ed-follow">
            <Button type="button" variant={picking ? "primary" : "outline"} size="sm" onClick={() => setPicking((p) => !p)}>
              <Crosshair aria-hidden="true" />{picking ? t("followCancel") : draft.follow ? t("followChange") : t("follow")}
            </Button>
            {draft.follow && !picking && (
              <Button type="button" variant="ghost" size="sm" onClick={() => setDraft((d) => ({ ...d, follow: null }))}>{t("followStop")}</Button>
            )}
            <span className="muted">{picking ? t("followPick") : draft.follow ? t(computed ? "followReady" : "followPending") : t("followHelp")}</span>
          </div>
        )}
        <DialogFooter>
          <Button type="button" variant="ghost" onClick={onClose}>{t("cancel")}</Button>
          <Button type="button" variant="outline" onClick={() => setDraft((d) => withLayout(data, clearReframe(d), d.layout ?? null))}>
            {t("reset")}
          </Button>
          <Button type="button" onClick={() => {
            if (target.index === null && empty) onClose();
            else onApply(updateTargets(montage, [target], () => draft));
          }}>{t("apply")}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
