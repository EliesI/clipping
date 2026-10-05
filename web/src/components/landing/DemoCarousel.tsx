"use client";
// Carrousel 3D des clips de démo (inspiré de la maquette d'un ami) : le clip du centre est mis en avant et joue en
// boucle, sans le son ; deux autres de chaque côté, inclinés, de plus en plus petits. Flèches, points, glissement au doigt, et flèches
// du clavier quand le carrousel a le focus. Sans clips (API muette) : trois emplacements neutres.
import { useEffect, useRef, useState } from "react";
import { motion, useReducedMotion } from "framer-motion";
import { ChevronLeft, ChevronRight, Film, Play, Volume2, VolumeX } from "lucide-react";
import { useTranslations } from "next-intl";
import { BACKEND } from "@/lib/api";
import type { Landing } from "@/lib/session";
import { cn } from "@/lib/utils";

const SLOTS = 5;

/** Place d'une carte par rapport à la carte active : 0 au centre, négatif à gauche, positif à droite (au plus 2). */
export function slot(i: number, active: number, n: number): number {
  let d = (i - active + n) % n;
  if (d > n / 2) d -= n;
  return d;
}

/** Clips rangés autour du centre par ordre d'importance : le 1er au centre, le 2e à droite, le 3e à gauche, puis
 *  les suivants aux extrémités (la config liste les clips du plus au moins important). */
export function arrange<T>(clips: T[]): T[] {
  const n = clips.length, out = new Array<T>(n);
  clips.forEach((c, rank) => {
    const offset = rank === 0 ? 0 : rank % 2 ? (rank + 1) / 2 : -rank / 2;
    out[(offset + n) % n] = c;
  });
  return out;
}

/** Position, taille, inclinaison et opacité d'une carte selon sa place. */
const POSE: Record<number, { x: string; scale: number; rotateY: number; opacity: number; z: number }> = {
  [-2]: { x: "-108%", scale: 0.7, rotateY: 24, opacity: 0.35, z: 1 },
  [-1]: { x: "-60%", scale: 0.84, rotateY: 16, opacity: 0.6, z: 2 },
  0: { x: "0%", scale: 1, rotateY: 0, opacity: 1, z: 3 },
  1: { x: "60%", scale: 0.84, rotateY: -16, opacity: 0.6, z: 2 },
  2: { x: "108%", scale: 0.7, rotateY: -24, opacity: 0.35, z: 1 },
};

export default function DemoCarousel({ demo }: { demo: Landing["demo"] }) {
  const t = useTranslations("landing.preview");
  const td = useTranslations("landing.demo");
  const clips = arrange(demo.slice(0, SLOTS));
  const n = clips.length || SLOTS;
  const [active, setActive] = useState(0);
  const [muted, setMuted] = useState(true);
  // volume du clip du centre (0–1), à mi-course par défaut : le son ne part jamais à fond
  const [volume, setVolume] = useState(0.5);
  const [started, setStarted] = useState(false);
  const reduced = !!useReducedMotion();
  const videos = useRef<(HTMLVideoElement | null)[]>([]);
  const touch = useRef<number | null>(null);
  const go = (d: number) => setActive((a) => (a + d + n) % n);

  // seul le clip du centre joue (sans lecture automatique si les animations sont réduites)
  useEffect(() => {
    videos.current.forEach((v, i) => {
      if (!v) return;
      v.muted = i !== active || muted || volume === 0;
      v.volume = volume;
      if (i === active && (!reduced || started)) v.play()?.catch?.(() => {});   // play() ne renvoie rien sur certains navigateurs
      else v.pause();
    });
  }, [active, muted, volume, reduced, started]);

  return (
    <figure id="demo" aria-label={t("label")} tabIndex={0}
      className="relative mx-auto mt-14 max-w-5xl scroll-mt-20 outline-none focus-visible:ring-2 focus-visible:ring-focus md:mt-20"
      onKeyDown={(e) => {
        if (e.key === "ArrowLeft") { e.preventDefault(); go(-1); }
        if (e.key === "ArrowRight") { e.preventDefault(); go(1); }
      }}
      onTouchStart={(e) => { touch.current = e.touches[0].clientX; }}
      onTouchEnd={(e) => {
        if (touch.current === null) return;
        const dx = e.changedTouches[0].clientX - touch.current;
        touch.current = null;
        if (Math.abs(dx) > 45) go(dx < 0 ? 1 : -1);
      }}>
      <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-1/2 -z-10 mx-auto size-[34rem] -translate-y-1/2 rounded-full bg-accent/20 blur-3xl" />
      <div className="relative h-[27rem] [perspective:1000px] sm:h-[32rem] md:h-[36rem]">
        {Array.from({ length: n }, (_, i) => {
          const s = slot(i, active, n), clip = clips[i], pose = POSE[Math.max(-2, Math.min(2, s))];
          return (
            <motion.div key={clip?.id ?? i} className="absolute top-0 left-1/2 aspect-[9/16] h-full -translate-x-1/2"
              style={{ zIndex: pose.z }}
              animate={{ x: pose.x, scale: pose.scale, rotateY: pose.rotateY, opacity: pose.opacity }}
              transition={{ type: "spring", stiffness: 260, damping: 26, mass: 0.7 }}
              onClick={() => { if (s !== 0) setActive(i); }}>
              <div className={cn("relative size-full overflow-hidden rounded-[2rem] border-[3px] bg-surface-raised shadow-overlay",
                s === 0 ? "border-accent" : "cursor-pointer border-border")}>
                {clip ? (
                  <video ref={(el) => { videos.current[i] = el; }} aria-label={clip.title} muted loop playsInline
                    preload="metadata" src={`${BACKEND}/landing/demos/${clip.id}/video`} className="size-full object-cover" />
                ) : (
                  <div role="img" aria-label={t("placeholder")} className="grid size-full place-items-center">
                    <Film aria-hidden="true" className="size-8 text-ink-faint" />
                  </div>
                )}
                {clip && s === 0 && reduced && !started && (
                  <button type="button" onClick={() => setStarted(true)} aria-label={td("play")}
                    className="absolute inset-0 m-auto flex size-14 items-center justify-center rounded-full bg-accent text-white">
                    <Play aria-hidden="true" className="size-6 fill-current" />
                  </button>
                )}
                {clip && s === 0 && (!reduced || started) && (
                  // son : bouton couper / remettre ; la barre de volume s'ouvre en fondu au survol du bouton (ou au focus,
                  // clavier et toucher). Les flèches et le glissement de la barre ne font pas défiler le carrousel.
                  <div className="group/sound absolute right-3 bottom-3 flex items-center rounded-full bg-scrim p-0.5 text-white"
                    onKeyDown={(e) => e.stopPropagation()} onTouchStart={(e) => e.stopPropagation()}
                    onTouchEnd={(e) => e.stopPropagation()} onClick={(e) => e.stopPropagation()}>
                    <input type="range" min={0} max={100} step={5} value={muted ? 0 : Math.round(volume * 100)}
                      aria-label={td("volume")}
                      className="h-9 w-0 min-w-0 accent-current opacity-0 transition-all duration-300 group-focus-within/sound:ml-3 group-focus-within/sound:w-24 group-focus-within/sound:opacity-100 group-hover/sound:ml-3 group-hover/sound:w-24 group-hover/sound:opacity-100"
                      onChange={(e) => { const v = Number(e.target.value) / 100; setVolume(v); setMuted(v === 0); }} />
                    <button type="button" onClick={() => setMuted((m) => !m)} aria-label={muted ? td("unmute") : td("mute")}
                      className="grid size-9 shrink-0 place-items-center rounded-full">
                      {muted || volume === 0 ? <VolumeX aria-hidden="true" className="size-5" /> : <Volume2 aria-hidden="true" className="size-5" />}
                    </button>
                  </div>
                )}
              </div>
            </motion.div>
          );
        })}
      </div>
      <div className="mt-6 flex items-center justify-center gap-4">
        <button type="button" onClick={() => go(-1)} aria-label={t("prev")}
          className="grid size-11 place-items-center rounded-full border border-border bg-surface text-ink shadow-soft hover:border-accent">
          <ChevronLeft aria-hidden="true" className="size-5" />
        </button>
        <div className="flex items-center gap-2">
          {Array.from({ length: n }, (_, i) => (
            <button key={i} type="button" onClick={() => setActive(i)} aria-label={t("goTo", { n: i + 1 })}
              aria-current={i === active || undefined}
              className={cn("h-2.5 rounded-full transition-all", i === active ? "w-8 bg-hero-accent" : "w-2.5 bg-hero-muted/50")} />
          ))}
        </div>
        <button type="button" onClick={() => go(1)} aria-label={t("next")}
          className="grid size-11 place-items-center rounded-full border border-border bg-surface text-ink shadow-soft hover:border-accent">
          <ChevronRight aria-hidden="true" className="size-5" />
        </button>
      </div>
      <figcaption className="mt-4 text-center text-sm text-hero-muted">{t("caption")}</figcaption>
    </figure>
  );
}
