"use client";
// « Comment ça marche » en trois étapes animées (inspiré de la maquette d'un ami) : une barre d'étapes qui avance
// toute seule (en pause au survol ou au focus, immobile si les animations sont réduites), des connecteurs courbes et
// une maquette vivante par étape (lien collé, téléphone 9:16 avec suivi du visage, téléchargement).
import { useEffect, useState } from "react";
import { motion, useReducedMotion } from "framer-motion";
import { ArrowRight, Captions, Check, Download, ScanFace, Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";
import { BACKEND } from "@/lib/api";
import type { Landing } from "@/lib/session";
import { cn } from "@/lib/utils";
import { InstagramLogo, TikTokLogo, TwitchLogo, YouTubeLogo } from "./BrandLogos";
import SectionHeading from "./SectionHeading";

export const STEPS = ["link", "cut", "edit"] as const;
const CYCLE_MS = 3800;

export default function HowItWorks({ demo = [] }: { demo?: Landing["demo"] }) {
  const t = useTranslations("landing.how");
  const reduced = !!useReducedMotion();
  const [active, setActive] = useState(0);
  const [paused, setPaused] = useState(false);
  useEffect(() => {
    if (reduced || paused) return;
    const id = setInterval(() => setActive((a) => (a + 1) % STEPS.length), CYCLE_MS);
    return () => clearInterval(id);
  }, [reduced, paused]);
  const clip = demo[1] ?? demo[0];

  return (
    <section id="how" aria-labelledby="how-title" className="scroll-mt-20 border-y border-border bg-surface"
      onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)} onBlur={() => setPaused(false)}>
      <div className="mx-auto max-w-6xl px-4 py-16 md:px-6 md:py-24">
        <SectionHeading id="how-title" eyebrow={t("eyebrow")} title={t("title")} text={t("text")} />

        {/* barre d'étapes */}
        <div className="mx-auto mt-10 flex max-w-3xl items-stretch gap-1.5 rounded-lg bg-surface-raised p-1.5">
          {STEPS.map((k, i) => (
            <button key={k} type="button" onClick={() => setActive(i)} aria-pressed={i === active}
              className={cn("flex min-h-12 flex-1 items-center gap-2.5 rounded-md px-3 text-left transition",
                i === active ? "bg-surface shadow-soft" : "text-ink-muted hover:text-ink")}>
              <span aria-hidden="true" className={cn("grid size-7 shrink-0 place-items-center rounded-full text-xs font-bold",
                i === active ? "bg-accent text-white" : "border border-border-strong")}>{i + 1}</span>
              <span className="min-w-0">
                <span className="block truncate text-sm font-semibold">{t(`steps.${k}.title`)}</span>
                <span className="hidden truncate text-xs text-ink-faint sm:block">{t(`steps.${k}.short`)}</span>
              </span>
            </button>
          ))}
        </div>

        <div className="relative mt-10">
          {/* connecteurs courbes entre les cartes (≥ md) */}
          <svg aria-hidden="true" viewBox="0 0 1000 48" preserveAspectRatio="none"
            className="absolute -top-7 left-0 hidden h-12 w-full text-accent md:block">
            {[[170, 500], [500, 830]].map(([a, b], i) => (
              <path key={i} d={`M ${a} 40 C ${a + 80} 0, ${b - 80} 0, ${b} 40`} fill="none" stroke="currentColor"
                strokeWidth="2" strokeDasharray="6 6" className={cn("transition-opacity", active > i ? "opacity-100" : "opacity-30")} />
            ))}
          </svg>
          <ol className="grid gap-6 md:grid-cols-3 md:gap-8">
            {STEPS.map((k, i) => (
              <li key={k} onMouseEnter={() => setActive(i)}
                className={cn("flex flex-col rounded-lg border bg-canvas p-5 transition duration-300 sm:p-6",
                  i === active ? "-translate-y-1.5 border-accent shadow-overlay" : "border-border")}>
                <span className="text-xs font-semibold tracking-wider text-accent-ink uppercase">{t("stepLabel", { n: i + 1 })}</span>
                <div className="relative mt-3 h-64 overflow-hidden rounded-md border border-border bg-surface-raised">
                  {k === "link" && <LinkMock active={i === active} />}
                  {k === "cut" && <CutMock active={i === active} clipId={clip?.id} />}
                  {k === "edit" && <ExportMock active={i === active} />}
                </div>
                <h3 className="mt-5 font-heading text-lg font-semibold">{t(`steps.${k}.title`)}</h3>
                <p className="mt-1.5 text-sm text-ink-muted">{t(`steps.${k}.text`)}</p>
              </li>
            ))}
          </ol>
        </div>
      </div>
    </section>
  );
}

/** Étape 1 : un lien collé dans la barre, puis l'analyse qui démarre. */
function LinkMock({ active }: { active: boolean }) {
  const t = useTranslations("landing.how.mock");
  return (
    <div className="flex h-full flex-col justify-center gap-3 p-4">
      <div className="flex items-center gap-2 text-xs text-ink-faint">
        <TwitchLogo className="size-4 text-accent-ink" />{t("source")}
      </div>
      <div className="flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-2.5 shadow-soft">
        <span className="truncate font-mono text-xs">{t("url")}</span>
        <span aria-hidden="true" className="h-4 w-0.5 shrink-0 animate-pulse bg-accent" />
      </div>
      <div className="flex flex-wrap gap-1.5 text-xs">
        {[YouTubeLogo, TwitchLogo].map((L, i) => (
          <span key={i} className="inline-flex items-center gap-1 rounded-full border border-border bg-surface px-2 py-1">
            <L className="size-3.5" />{i ? "Twitch" : "YouTube"}
          </span>
        ))}
        <span className="inline-flex items-center gap-1 rounded-full border border-border bg-surface px-2 py-1">{t("file")}</span>
      </div>
      <motion.div className="mt-1 h-1.5 overflow-hidden rounded-full bg-border" aria-hidden="true">
        <motion.div className="h-full rounded-full bg-accent" initial={{ width: "8%" }}
          animate={{ width: active ? "100%" : "8%" }} transition={{ duration: active ? 3.2 : 0.3, ease: "easeInOut" }} />
      </motion.div>
      <p className="flex items-center gap-1.5 text-xs text-ink-muted"><Sparkles aria-hidden="true" className="size-3.5 text-accent-ink" />{t("scan")}</p>
    </div>
  );
}

/** Étape 2 : téléphone 9:16 qui joue un clip de démo, cadre de suivi du visage, sous-titres. */
function CutMock({ active, clipId }: { active: boolean; clipId?: number }) {
  const t = useTranslations("landing.how.mock");
  return (
    <div className="flex h-full items-center justify-center gap-3 p-3">
      <span className="hidden flex-col gap-2 text-[11px] text-ink-muted lg:flex">
        <span className="inline-flex items-center gap-1 rounded-full border border-border bg-surface px-2 py-1"><ScanFace aria-hidden="true" className="size-3.5 text-accent-ink" />{t("track")}</span>
        <span className="inline-flex items-center gap-1 rounded-full border border-border bg-surface px-2 py-1"><Captions aria-hidden="true" className="size-3.5 text-accent-ink" />{t("subs")}</span>
      </span>
      <div className="relative aspect-[9/16] h-[92%] overflow-hidden rounded-[1.25rem] border-2 border-accent bg-surface shadow-overlay">
        {clipId ? (
          <video aria-hidden="true" src={`${BACKEND}/landing/demos/${clipId}/video`} muted loop playsInline autoPlay
            preload="metadata" className="size-full object-cover" />
        ) : <div className="size-full bg-linear-to-b from-accent-soft to-surface-raised" />}
        <motion.span aria-hidden="true" className="absolute top-[22%] left-1/2 size-14 -translate-x-1/2 rounded-md border-2 border-accent"
          animate={active ? { scale: [1, 1.08, 1], opacity: [0.7, 1, 0.7] } : { scale: 1, opacity: 0.6 }}
          transition={{ duration: 1.6, repeat: active ? Infinity : 0 }} />
        <span className="absolute top-2 left-2 rounded-full bg-scrim px-2 py-0.5 text-[10px] font-semibold text-white">9:16</span>
      </div>
    </div>
  );
}

/** Étape 3 : retouche terminée, téléchargement, clip prêt pour les trois réseaux. */
function ExportMock({ active }: { active: boolean }) {
  const t = useTranslations("landing.how.mock");
  const nets = [{ L: TikTokLogo, n: "TikTok" }, { L: YouTubeLogo, n: "Shorts" }, { L: InstagramLogo, n: "Reels" }];
  return (
    <div className="flex h-full flex-col justify-center gap-2.5 p-4">
      <p className="text-xs font-semibold text-ink-muted">{t("ready")}</p>
      {nets.map(({ L, n }, i) => (
        <motion.div key={n} className="flex items-center justify-between rounded-md border border-border bg-surface px-3 py-2 text-sm"
          animate={active ? { borderColor: ["var(--border)", "var(--accent)", "var(--border)"] } : {}}
          transition={{ duration: 1.8, delay: i * 0.5, repeat: active ? Infinity : 0, repeatDelay: 1.2 }}>
          <span className="flex items-center gap-2"><L className="size-4" />{n}</span>
          <span className="flex items-center gap-1 text-xs text-success-ink"><Check aria-hidden="true" className="size-3.5" />9:16</span>
        </motion.div>
      ))}
      <span className="mt-1 inline-flex min-h-10 items-center justify-center gap-2 rounded-full bg-accent px-4 text-sm font-semibold text-white">
        <Download aria-hidden="true" className="size-4" />{t("download")}<ArrowRight aria-hidden="true" className="size-4" />
      </span>
    </div>
  );
}
