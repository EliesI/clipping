"use client";
// Aperçu fidèle du clip : l'image source recadrée avec les formules du moteur, dessinée sur un canvas
// 1080×1920, et les sous-titres ASS du rendu affichés par JASSUB (libass) sur un second canvas.
import { useEffect, useRef } from "react";
import JASSUB from "jassub";
import { BACKEND } from "@/lib/api";
import { clipStart, composeRects, frameAt, singleRect, stackRects } from "@/lib/framing";
import type { EditorData, Montage } from "@/lib/types";

const OUT_W = 1080, OUT_H = 1920, FACE_FRAC = 0.28;
const EMPTY_ASS = "[Script Info]\nScriptType: v4.00+\n";

type Media = HTMLImageElement | HTMLVideoElement | HTMLAudioElement;
type Source = HTMLVideoElement | HTMLImageElement;

interface Props { data: EditorData; montage: Montage; ass: string | null; band: number; playing: boolean;
  time: number; onTime: (srcTime: number) => void; onEnded: () => void; }

/** Pas minimal (s) entre deux remontées de la position pendant la lecture : évite de re-rendre l'éditeur à chaque image. */
const TIME_STEP = 0.1;

/** Clé stable d'une piste importée : deux pistes du même fichier ont chacune leur élément. */
const trackKey = (kind: "broll" | "music", i: number, asset: string) => `${kind}:${i}:${asset}`;

/** Image source étirée en « cover » dans [x, y, l, h], floutée et assombrie (fonds de band_background et fit_box). */
function drawBlurred(ctx: CanvasRenderingContext2D, src: Source, sw: number, sh: number, [x, y, w, h]: number[],
                     blur: number, light: number) {
  const sc = Math.max(w / sw, h / sh);
  ctx.save();
  ctx.beginPath(); ctx.rect(x, y, w, h); ctx.clip();
  ctx.filter = `blur(${blur}px) brightness(${light})`;
  ctx.drawImage(src, x + (w - sw * sc) / 2, y + (h - sh * sc) / 2, sw * sc, sh * sc);
  ctx.restore();
}

/** Comme fit_box : la zone utile `box` agrandie (60 % de la hauteur au plus) sur un fond flou de l'image entière. */
function drawFitBox(ctx: CanvasRenderingContext2D, src: Source, sw: number, sh: number, box: number[] | null,
                    area: number[]) {
  const [ax, ay, aw, ah] = area;
  drawBlurred(ctx, src, sw, sh, area, 40, 0.85);
  const [bx, by, bw, bh] = box ?? [0, 0, 1, 1];
  const fs = Math.min(aw / (bw * sw), ah * 0.6 / (bh * sh));
  const dw = bw * sw * fs, dh = bh * sh * fs, top = Math.max(0, (ah - dh) / 2 - 80);
  ctx.drawImage(src, bx * sw, by * sh, bw * sw, bh * sh, ax + (aw - dw) / 2, ay + top, dw, dh);
}

/** Cale un élément média sur l'instant source `t` d'une piste qui commence à `start` (décalage `offset`). */
function follow(el: HTMLMediaElement, t: number, start: number, offset: number, playing: boolean) {
  const want = t - start + offset;
  if (Math.abs(el.currentTime - want) > 0.15) el.currentTime = want;
  if (playing && el.paused) el.play().catch(() => {});
  if (!playing && !el.paused) el.pause();
}

export default function Preview({ data, montage, ass, band, playing, time, onTime, onEnded }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const subsBox = useRef<HTMLDivElement>(null);
  const jassub = useRef<JASSUB | null>(null);
  const assRef = useRef(ass);
  const media = useRef<Record<string, Media>>({});
  const playingRef = useRef(playing);
  const reported = useRef(time);

  // sous-titres : une instance JASSUB en mode canvas. JASSUB transfère le canvas à son worker et le retire
  // du DOM à la destruction : il a donc son propre canvas, créé ici plutôt que géré par React.
  useEffect(() => {
    const box = subsBox.current;
    if (!box) return;
    const canvas = document.createElement("canvas");
    canvas.width = OUT_W; canvas.height = OUT_H;
    canvas.className = "preview-subs";
    box.appendChild(canvas);
    const first = assRef.current;
    const inst = new JASSUB({ canvas, subContent: first ?? EMPTY_ASS,
      fonts: data.font_files.map((u) => `${BACKEND}${u}`) });
    let alive = true;
    // l'instance ne sert qu'une fois prête ; la piste a pu changer entre-temps
    inst.ready.then(() => {
      if (!alive) return;
      jassub.current = inst;
      if (assRef.current && assRef.current !== first) inst.renderer.setTrack(assRef.current);
    }).catch(() => {});
    return () => { alive = false; jassub.current = null; inst.destroy(); canvas.remove(); };
    // la piste suit l'effet suivant ; on ne recrée l'instance que pour un autre clip
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data.clip.id]);
  useEffect(() => {
    assRef.current = ass;
    if (ass) jassub.current?.renderer.setTrack(ass);
  }, [ass]);

  // fichiers importés : un élément par piste ; ceux qui ne correspondent plus à aucune piste sont arrêtés et libérés
  useEffect(() => {
    const wanted = [...montage.broll.map((b, i) => [trackKey("broll", i, b.asset), b.asset]),
                    ...montage.music.map((m, i) => [trackKey("music", i, m.asset), m.asset])];
    const keep = new Set(wanted.map(([k]) => k));
    for (const [k, el] of Object.entries(media.current)) {
      if (keep.has(k)) continue;
      if (!(el instanceof HTMLImageElement)) { el.pause(); el.removeAttribute("src"); el.load(); }
      delete media.current[k];
    }
    for (const [key, asset] of wanted) {
      if (media.current[key]) continue;
      const url = `${BACKEND}/clips/${data.clip.id}/assets/${encodeURIComponent(asset)}`;
      const lower = asset.toLowerCase();
      const el: Media = /\.(png|jpe?g|webp)$/.test(lower) ? new Image()
        : /\.(mp4|mov|webm|mkv)$/.test(lower) ? Object.assign(document.createElement("video"), { playsInline: true })
        : new Audio();
      if (!(el instanceof HTMLImageElement)) el.preload = "auto";
      el.src = url;
      media.current[key] = el;
    }
  }, [montage.broll, montage.music, data.clip.id]);
  // à la sortie, plus aucun son ne doit continuer
  useEffect(() => () => {
    for (const el of Object.values(media.current)) if (!(el instanceof HTMLImageElement)) el.pause();
  }, []);

  // lecture et position
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    v.volume = Math.min(1, montage.voice_volume);
    playingRef.current = playing;
    if (playing) { v.play().catch(() => {}); return; }
    v.pause();
    // position exacte à l'arrêt (pendant la lecture, elle n'est remontée que tous les TIME_STEP)
    if (Math.abs(v.currentTime - reported.current) > 1e-3) { reported.current = v.currentTime; onTime(v.currentTime); }
  }, [playing, montage.voice_volume, onTime]);
  useEffect(() => {
    // déplacement demandé par l'éditeur (pas l'écho de nos propres remontées)
    const v = videoRef.current;
    if (v && !playingRef.current && Math.abs(v.currentTime - time) > 0.02) v.currentTime = time;
    reported.current = time;
  }, [time]);

  // boucle de dessin
  useEffect(() => {
    let raf = 0;
    const draw = () => {
      const v = videoRef.current, c = canvasRef.current, plan = data.plan;
      if (v && c && plan && v.readyState >= 2) {
        const t = v.currentTime;
        if (playing && t >= montage.trim.end) { v.pause(); reported.current = t; onTime(t); onEnded(); }
        else if (playing && Math.abs(t - reported.current) >= TIME_STEP) { reported.current = t; onTime(t); }
        const ctx = c.getContext("2d")!;
        const w = data.video.width, h = data.video.height, f = frameAt(plan, t, montage);
        // comme compose() : bandeau titre en haut, image cadrée sur la hauteur restante
        const layout = f.layout === "STACK" && !(f.sx && f.sy && f.size) ? "S0" : f.layout;
        const comp = composeRects(layout, band, OUT_W, OUT_H);
        ctx.fillStyle = "#000"; ctx.fillRect(0, 0, OUT_W, OUT_H);
        if (comp.band) drawBlurred(ctx, v, w, h, comp.band, 32, 0.6);   // band_background
        if (layout === "FIT") {   // capture d'écran : zone utile sur fond flou (fit_box)
          drawFitBox(ctx, v, w, h, f.box, comp.panels[0]);
        } else if (layout === "STACK") {
          stackRects(w, h, f.sx!, f.sy!, f.size!, FACE_FRAC, OUT_W, comp.areaH)
            .forEach(([x, y, pw, ph], j) => ctx.drawImage(v, x, y, pw, ph, ...(comp.panels[j] as [number, number, number, number])));
        } else {
          const [x, y, cw, ch] = singleRect(w, h, f.x, f.zoom, OUT_W, comp.areaH);
          ctx.drawImage(v, x, y, cw, ch, ...(comp.panels[0] as [number, number, number, number]));
        }
        // B-roll : remplace toute l'image de sortie, bandeau compris (comme BrollLayer)
        montage.broll.forEach((b, i) => {
          const el = media.current[trackKey("broll", i, b.asset)] as Source | undefined;
          if (!el) return;
          const isVideo = el instanceof HTMLVideoElement;
          if (t < b.start || t >= b.end) { if (isVideo && !el.paused) el.pause(); return; }
          const sw = isVideo ? el.videoWidth : el.naturalWidth, sh = isVideo ? el.videoHeight : el.naturalHeight;
          if (isVideo) { el.muted = !b.sound; follow(el, t, b.start, b.offset, playing); }
          if (!sw) return;
          if (b.fit === "cover") {
            const sc = Math.max(OUT_W / sw, OUT_H / sh);
            ctx.drawImage(el, (OUT_W - sw * sc) / 2, (OUT_H - sh * sc) / 2, sw * sc, sh * sc);
          } else drawFitBox(ctx, el, sw, sh, null, [0, 0, OUT_W, OUT_H]);
        });
        montage.music.forEach((m, i) => {
          const el = media.current[trackKey("music", i, m.asset)] as HTMLAudioElement | undefined;
          if (!el) return;
          if (t < m.start || t >= m.end) { if (!el.paused) el.pause(); return; }
          el.volume = Math.min(1, Math.max(0, m.volume));
          follow(el, t, m.start, m.offset, playing);
        });
        // le zéro du fichier ASS est le début réel du clip rendu (calé sur une image)
        jassub.current?.manualRender({ expectedDisplayTime: performance.now(), width: OUT_W, height: OUT_H,
          mediaTime: t - clipStart(plan, montage.trim.start) }).catch(() => {});
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [data, montage, band, playing, onTime, onEnded]);

  return (
    <div className="preview">
      <video ref={videoRef} src={`${BACKEND}/videos/${data.video.id}/source`} preload="auto" playsInline hidden
        crossOrigin="anonymous" />
      <canvas ref={canvasRef} width={OUT_W} height={OUT_H} className="preview-frame" />
      <div ref={subsBox} className="preview-subs-box" />
    </div>
  );
}
