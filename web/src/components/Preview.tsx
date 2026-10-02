"use client";
// Aperçu fidèle du clip : l'image source recadrée avec les formules du moteur, dessinée sur un canvas
// 1080×1920, et les sous-titres ASS du rendu affichés par JASSUB (libass) sur un second canvas.
import { useEffect, useRef } from "react";
import JASSUB from "jassub";
import { BACKEND } from "@/lib/api";
import { clipStart, frameAt, singleRect, stackRects } from "@/lib/framing";
import type { EditorData, Montage } from "@/lib/types";

const OUT_W = 1080, OUT_H = 1920, FACE_FRAC = 0.28;
const EMPTY_ASS = "[Script Info]\nScriptType: v4.00+\n";

type Media = HTMLImageElement | HTMLVideoElement | HTMLAudioElement;

interface Props { data: EditorData; montage: Montage; ass: string | null; playing: boolean;
  time: number; onTime: (srcTime: number) => void; onEnded: () => void; }

/** Cale un élément média sur l'instant source `t` d'une piste qui commence à `start` (décalage `offset`). */
function follow(el: HTMLMediaElement, t: number, start: number, offset: number, playing: boolean) {
  const want = t - start + offset;
  if (Math.abs(el.currentTime - want) > 0.15) el.currentTime = want;
  if (playing && el.paused) el.play().catch(() => {});
  if (!playing && !el.paused) el.pause();
}

export default function Preview({ data, montage, ass, playing, time, onTime, onEnded }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const subsBox = useRef<HTMLDivElement>(null);
  const jassub = useRef<JASSUB | null>(null);
  const assRef = useRef(ass);
  const media = useRef<Record<string, Media>>({});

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

  // fichiers importés (B-roll, musiques)
  useEffect(() => {
    for (const it of [...montage.broll, ...montage.music]) {
      if (media.current[it.asset]) continue;
      const url = `${BACKEND}/clips/${data.clip.id}/assets/${encodeURIComponent(it.asset)}`;
      const lower = it.asset.toLowerCase();
      const el: Media = /\.(png|jpe?g|webp)$/.test(lower) ? new Image()
        : /\.(mp4|mov|webm|mkv)$/.test(lower) ? Object.assign(document.createElement("video"), { playsInline: true })
        : new Audio();
      if ("preload" in el) el.preload = "auto";
      el.src = url;
      media.current[it.asset] = el;
    }
  }, [montage.broll, montage.music, data.clip.id]);
  // à la sortie, plus aucun son ne doit continuer
  useEffect(() => () => {
    for (const el of Object.values(media.current)) if ("pause" in el) el.pause();
  }, []);

  // lecture et position
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    v.volume = Math.min(1, montage.voice_volume);
    if (playing) v.play().catch(() => {}); else v.pause();
  }, [playing, montage.voice_volume]);
  useEffect(() => {
    const v = videoRef.current;
    if (v && !playing && Math.abs(v.currentTime - time) > 0.02) v.currentTime = time;
  }, [time, playing]);

  // boucle de dessin
  useEffect(() => {
    let raf = 0;
    const draw = () => {
      const v = videoRef.current, c = canvasRef.current, plan = data.plan;
      if (v && c && plan && v.readyState >= 2) {
        const t = v.currentTime;
        if (playing && t >= montage.trim.end) { onEnded(); v.pause(); }
        if (playing) onTime(t);
        const ctx = c.getContext("2d")!;
        const w = data.video.width, h = data.video.height, f = frameAt(plan, t, montage);
        ctx.fillStyle = "#000"; ctx.fillRect(0, 0, OUT_W, OUT_H);
        if (f.layout === "FIT") {   // capture d'écran : zone utile sur fond flou (fit_box)
          ctx.save(); ctx.filter = "blur(28px) brightness(0.85)";
          const sc = Math.max(OUT_W / w, OUT_H / h);
          ctx.drawImage(v, (OUT_W - w * sc) / 2, (OUT_H - h * sc) / 2, w * sc, h * sc); ctx.restore();
          const [bx, by, bw, bh] = f.box ?? [0, 0, 1, 1];
          const fs = Math.min(OUT_W / (bw * w), OUT_H * 0.6 / (bh * h));
          const dw = bw * w * fs, dh = bh * h * fs, top = Math.max(0, (OUT_H - dh) / 2 - 80);
          ctx.drawImage(v, bx * w, by * h, bw * w, bh * h, (OUT_W - dw) / 2, top, dw, dh);
        } else if (f.layout === "STACK" && f.sx && f.sy && f.size) {
          stackRects(w, h, f.sx, f.sy, f.size, FACE_FRAC, OUT_W, OUT_H)
            .forEach(([x, y, pw, ph], j) => ctx.drawImage(v, x, y, pw, ph, 0, j * OUT_H / 2, OUT_W, OUT_H / 2));
        } else {
          const [x, y, cw, ch] = singleRect(w, h, f.x, f.zoom, OUT_W, OUT_H);
          ctx.drawImage(v, x, y, cw, ch, 0, 0, OUT_W, OUT_H);
        }
        for (const b of montage.broll) {
          const el = media.current[b.asset] as HTMLImageElement | HTMLVideoElement | undefined;
          if (!el) continue;
          const isVideo = el instanceof HTMLVideoElement;
          if (t < b.start || t >= b.end) { if (isVideo && !el.paused) el.pause(); continue; }
          const sw = isVideo ? el.videoWidth : el.naturalWidth, sh = isVideo ? el.videoHeight : el.naturalHeight;
          if (isVideo) { el.muted = !b.sound; follow(el, t, b.start, b.offset, playing); }
          if (!sw) continue;
          const sc = b.fit === "cover" ? Math.max(OUT_W / sw, OUT_H / sh) : Math.min(OUT_W / sw, OUT_H / sh);
          ctx.drawImage(el, (OUT_W - sw * sc) / 2, (OUT_H - sh * sc) / 2, sw * sc, sh * sc);
        }
        for (const m of montage.music) {
          const el = media.current[m.asset] as HTMLAudioElement | undefined;
          if (!el) continue;
          if (t < m.start || t >= m.end) { if (!el.paused) el.pause(); continue; }
          el.volume = Math.min(1, Math.max(0, m.volume));
          follow(el, t, m.start, m.offset, playing);
        }
        // le zéro du fichier ASS est le début réel du clip rendu (calé sur une image)
        jassub.current?.manualRender({ expectedDisplayTime: performance.now(), width: OUT_W, height: OUT_H,
          mediaTime: t - clipStart(plan, montage.trim.start) }).catch(() => {});
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [data, montage, playing, onTime, onEnded]);

  return (
    <div className="preview">
      <video ref={videoRef} src={`${BACKEND}/videos/${data.video.id}/source`} preload="auto" playsInline hidden
        crossOrigin="anonymous" />
      <canvas ref={canvasRef} width={OUT_W} height={OUT_H} className="preview-frame" />
      <div ref={subsBox} className="preview-subs-box" />
    </div>
  );
}
