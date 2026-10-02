"use client";
import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Play } from "lucide-react";
import { BACKEND } from "@/lib/api";
import { cn } from "@/lib/utils";

const REDUCED = "(prefers-reduced-motion: reduce)";

/** Clip de démonstration : lecture muette en boucle ; sous `prefers-reduced-motion`, pas de lecture automatique
 *  (première image et bouton « Lire »). `className` : largeur et marges de la vignette (fusionnées). */
export default function DemoClip({ id, title, className }: { id: number; title: string; className?: string }) {
  const t = useTranslations("landing.demo");
  const [muted, setMuted] = useState(true);
  const [reduced, setReduced] = useState(false);
  const [started, setStarted] = useState(false);
  const ref = useRef<HTMLVideoElement>(null);
  // React ne reflète pas toujours `muted` sur l'élément : on l'applique à la main.
  useEffect(() => { if (ref.current) ref.current.muted = muted; }, [muted]);
  useEffect(() => {
    const mq = window.matchMedia(REDUCED);
    const sync = () => setReduced(mq.matches);
    sync();
    mq.addEventListener?.("change", sync);
    return () => mq.removeEventListener?.("change", sync);
  }, []);
  // le réglage est connu après l'hydratation : le navigateur a pu démarrer la lecture, on l'arrête alors
  useEffect(() => { if (reduced && !started) ref.current?.pause?.(); }, [reduced, started]);

  const waiting = reduced && !started;
  return (
    <figure className={cn("relative m-0 w-[min(16rem,70vw)] shrink-0 snap-center first:ml-auto last:mr-auto", className)}>
      <video ref={ref} aria-label={title} src={`${BACKEND}/landing/clips/${id}/video`} muted={muted}
        autoPlay={!reduced} loop playsInline preload="metadata" controls={reduced && started}
        className="block aspect-[9/16] w-full rounded-lg bg-surface-raised shadow-soft" />
      {waiting ? (
        <button type="button" onClick={() => { setStarted(true); void ref.current?.play(); }}
          className="absolute inset-0 m-auto flex size-14 items-center justify-center rounded-full bg-accent text-white outline-none hover:bg-accent-hover focus-visible:ring-2 focus-visible:ring-focus focus-visible:ring-offset-2 focus-visible:ring-offset-canvas"
          aria-label={t("play")}>
          <Play aria-hidden="true" className="size-6 fill-current" />
        </button>
      ) : (
        <button type="button" onClick={() => setMuted((m) => !m)}
          className="absolute bottom-3 left-1/2 min-h-10 -translate-x-1/2 rounded-full bg-scrim px-4 text-sm whitespace-nowrap text-white outline-none focus-visible:ring-2 focus-visible:ring-focus md:min-h-8">
          {muted ? t("unmute") : t("mute")}
        </button>
      )}
    </figure>
  );
}
