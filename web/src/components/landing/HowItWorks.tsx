"use client";
// « Comment ça marche », repris du bloc de la maquette d'un ami et passé dans notre DA : en-tête à gauche (pastille,
// titre sur deux lignes avec mot clé en dégradé), barre des trois étapes qui avance toute seule (en pause au survol),
// connecteurs courbes fléchés, trois cartes à maquette vivante : lien collé, téléphone 9:16 avec suivi du visage,
// clip prêt pour les trois réseaux avec un curseur qui clique sur « Télécharger ». Couleurs des étapes : indigo,
// violet, fuchsia (tokens). Immobile si les animations sont réduites.
import { useEffect, useState } from "react";
import { motion, useReducedMotion } from "framer-motion";
import { ArrowRight, Check, CheckCircle2, Download, Maximize2, ScanFace, Scissors, Sparkles } from "lucide-react";
import { useTranslations } from "next-intl";
import { BACKEND } from "@/lib/api";
import type { Landing } from "@/lib/session";
import { cn } from "@/lib/utils";
import { InstagramLogo, TikTokLogo, TwitchLogo, YouTubeLogo } from "./BrandLogos";

export const STEPS = ["link", "cut", "edit"] as const;
const CYCLE_MS = 3800;

/** Couleur de chaque étape (classes complètes : Tailwind les repère dans le code). */
const TONE = [
  { dot: "bg-brand-indigo text-white", soft: "border-brand-indigo/30 bg-brand-indigo/10", ring: "border-brand-indigo/40",
    card: "border-brand-indigo/80 shadow-[0_16px_44px_color-mix(in_srgb,var(--brand-indigo)_22%,transparent)]",
    glow: "var(--brand-indigo)" },
  { dot: "bg-accent text-white", soft: "border-accent/30 bg-accent/10", ring: "border-accent/40",
    card: "border-accent/80 shadow-[0_16px_44px_color-mix(in_srgb,var(--accent)_22%,transparent)]", glow: "var(--accent)" },
  { dot: "bg-brand-fuchsia text-white", soft: "border-brand-fuchsia/30 bg-brand-fuchsia/10", ring: "border-brand-fuchsia/40",
    card: "border-brand-fuchsia/80 shadow-[0_16px_44px_color-mix(in_srgb,var(--brand-fuchsia)_22%,transparent)]",
    glow: "var(--brand-fuchsia)" },
] as const;

const halo = (c: string, at: string) => `radial-gradient(circle at ${at}, color-mix(in srgb, ${c} 22%, transparent) 0%, transparent 62%)`;

export default function HowItWorks({ demo = [] }: { demo?: Landing["demo"] }) {
  const t = useTranslations("landing.how");
  const reduced = !!useReducedMotion();
  const [active, setActive] = useState(0);
  const [hover, setHover] = useState(false);
  useEffect(() => {
    if (reduced || hover) return;
    const id = setInterval(() => setActive((a) => (a + 1) % STEPS.length), CYCLE_MS);
    return () => clearInterval(id);
  }, [reduced, hover]);
  const pause = { onMouseEnter: () => setHover(true), onMouseLeave: () => setHover(false),
    onFocus: () => setHover(true), onBlur: () => setHover(false) };

  return (
    <section id="how" aria-labelledby="how-title" className="mx-auto max-w-6xl scroll-mt-20 px-4 py-20 md:px-6 md:py-28">
      {/* en-tête aligné à gauche */}
      <div className="mb-12 max-w-4xl">
        <span className="mb-5 inline-flex items-center gap-2 rounded-full border border-accent/20 bg-accent-soft px-3.5 py-1.5 text-xs font-semibold text-accent-ink">
          <span aria-hidden="true" className="size-2 animate-pulse rounded-full bg-success-ink" />{t("pill")}
        </span>
        <h2 id="how-title" className="font-heading text-3xl leading-[1.15] font-bold tracking-tight sm:text-4xl md:text-5xl">
          <span className="block">{t("title1")}</span>
          <span className="block">
            {t("title2")}{" "}
            <span className="bg-linear-to-r from-brand-indigo via-accent to-brand-fuchsia bg-clip-text whitespace-nowrap text-transparent">{t("title3")}</span>
          </span>
        </h2>
        <p className="mt-4 max-w-2xl text-base text-ink-muted sm:text-lg">{t("text")}</p>
      </div>

      {/* barre des trois étapes */}
      <div {...pause} className="mb-14 flex max-w-3xl flex-col items-stretch gap-3 rounded-lg border border-border bg-surface-raised p-2 sm:flex-row sm:items-center sm:gap-4 sm:p-2.5">
        {STEPS.map((k, i) => (
          <div key={k} className="contents">
            {i > 0 && <ArrowRight aria-hidden="true" className="hidden size-4 shrink-0 text-ink-faint sm:block" />}
            <button type="button" aria-pressed={i === active} onClick={() => setActive(i)} onMouseEnter={() => setActive(i)}
              className={cn("flex min-h-12 flex-1 items-center gap-3 rounded-md border px-3.5 py-2.5 text-left transition",
                i === active ? cn("bg-surface shadow-soft", TONE[i].ring) : "border-transparent hover:bg-surface/60")}>
              <span aria-hidden="true" className={cn("grid size-7 shrink-0 place-items-center rounded-full text-xs font-bold",
                i === active ? TONE[i].dot : "bg-border text-ink-muted")}>{i + 1}</span>
              <span className="min-w-0">
                <span className={cn("block truncate text-xs", i === active ? "font-bold text-ink" : "font-medium text-ink-muted")}>
                  {i + 1}. {t(`steps.${k}.title`)}
                </span>
                <span className="block truncate text-[11px] text-ink-faint">{t(`steps.${k}.short`)}</span>
              </span>
            </button>
          </div>
        ))}
      </div>

      <div {...pause} className="relative">
        {/* connecteurs courbes fléchés entre les cartes (≥ md) */}
        <svg aria-hidden="true" viewBox="0 0 1000 48" fill="none" preserveAspectRatio="none"
          className="pointer-events-none absolute -top-10 right-0 left-0 z-10 hidden h-12 w-full md:block">
          <defs>
            <linearGradient id="how-c1" x1="0%" x2="100%"><stop offset="0%" stopColor="var(--brand-indigo)" /><stop offset="100%" stopColor="var(--accent)" /></linearGradient>
            <linearGradient id="how-c2" x1="0%" x2="100%"><stop offset="0%" stopColor="var(--accent)" /><stop offset="100%" stopColor="var(--brand-fuchsia)" /></linearGradient>
          </defs>
          <path d="M 280 40 C 330 8, 360 8, 410 40" stroke="url(#how-c1)" strokeWidth="2.5" strokeDasharray="5 5"
            className={active === 0 ? "animate-pulse" : "opacity-40"} />
          <polygon points="412,40 402,33 405,43" fill="var(--accent)" className={active === 0 ? "" : "opacity-40"} />
          <path d="M 615 40 C 665 8, 695 8, 745 40" stroke="url(#how-c2)" strokeWidth="2.5" strokeDasharray="5 5"
            className={active === 1 ? "animate-pulse" : "opacity-40"} />
          <polygon points="747,40 737,33 740,43" fill="var(--brand-fuchsia)" className={active === 1 ? "" : "opacity-40"} />
        </svg>

        <ol className="grid items-stretch gap-6 sm:gap-8 md:grid-cols-3">
          {STEPS.map((k, i) => (
            <li key={k} onMouseEnter={() => setActive(i)}
              className={cn("group relative flex min-w-0 flex-col justify-between rounded-[1.75rem] border bg-surface p-6 transition duration-300 sm:p-7",
                i === active ? cn("-translate-y-1.5", TONE[i].card) : "border-border shadow-soft hover:border-border-strong")}>
              <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                <span className={cn("inline-flex min-w-0 items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-bold whitespace-nowrap text-ink", TONE[i].soft)}>
                  <span aria-hidden="true" className={cn("grid size-5 place-items-center rounded-full text-[10px] font-bold", TONE[i].dot)}>{i + 1}</span>
                  {t(`cards.${k}.badge`)}
                </span>
                <span className="shrink-0 font-mono text-[11px] font-medium whitespace-nowrap text-ink-faint">{t(`cards.${k}.corner`)}</span>
              </div>
              <div className="relative mb-6 flex h-[280px] w-full flex-col justify-between overflow-hidden rounded-lg border border-border bg-surface-raised p-3.5 sm:h-[300px]">
                <div aria-hidden="true" className="absolute inset-0 opacity-70 transition-opacity group-hover:opacity-90"
                  style={{ background: `${halo(TONE[i].glow, "12% 80%")}, ${halo("var(--brand-indigo)", "85% 20%")}` }} />
                {k === "link" && <LinkMock />}
                {k === "cut" && <CutMock clipId={demo[0]?.id} />}
                {k === "edit" && <ExportMock clipId={(demo[2] ?? demo[1] ?? demo[0])?.id} active={i === active} reduced={reduced} />}
              </div>
              <div>
                <h3 className="font-heading text-lg font-bold tracking-tight">{t(`steps.${k}.title`)}</h3>
                <p className="mt-2 text-sm leading-relaxed text-ink-muted">{t(`steps.${k}.text`)}</p>
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}

const pill = "inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-2.5 py-1 text-[10px] font-semibold text-ink-muted shadow-soft";

/** Étape 1 : source, barre d'adresse avec curseur qui clignote, sources acceptées. */
function LinkMock() {
  const t = useTranslations("landing.how.mock");
  return (
    <>
      <div className="relative z-10 flex items-center justify-between gap-2">
        <span className={pill}><TwitchLogo className="size-3 text-accent-ink" />{t("source")}</span>
        <span className="text-[10px] font-medium text-success-ink">{t("autoScan")}</span>
      </div>
      <div className="relative z-10 my-auto flex items-center gap-2 rounded-lg border border-border bg-surface p-4 shadow-overlay">
        <span aria-hidden="true" className="h-6 w-0.5 shrink-0 animate-pulse bg-accent" />
        <span className="truncate text-xs font-medium text-ink sm:text-sm">{t("url")}</span>
      </div>
      <div className="relative z-10 flex items-center justify-between text-[10px] font-medium text-ink-muted">
        <span className="flex items-center gap-1.5">
          {["YouTube", "Twitch", t("file")].map((n) => (
            <span key={n} className="rounded-md border border-border bg-surface px-2 py-0.5">{n}</span>
          ))}
        </span>
        <span className="font-semibold text-accent-ink">{t("oneClick")}</span>
      </div>
    </>
  );
}

/** Étape 2 : passage du 16:9 au 9:16, téléphone qui joue un clip de démo avec le cadre de suivi du visage. */
function CutMock({ clipId }: { clipId?: number }) {
  const t = useTranslations("landing.how.mock");
  return (
    <>
      <div className="relative z-10 flex items-center justify-between gap-2">
        <span className={cn(pill, "text-[11px] text-ink")}><Maximize2 aria-hidden="true" className="size-3 text-accent-ink" />{t("ratio")}</span>
        <span className="inline-flex items-center gap-1 rounded-full border border-border bg-surface px-2 py-0.5 text-[10px] font-medium text-success-ink">
          <span aria-hidden="true" className="size-1.5 animate-pulse rounded-full bg-success-ink" />{t("track")}
        </span>
      </div>
      <div className="relative z-10 my-auto flex items-center justify-center">
        <span className="mr-2 hidden items-center gap-1 rounded-md bg-scrim px-2 py-1 text-[10px] font-medium text-white sm:flex">
          <ScanFace aria-hidden="true" className="size-3" />{t("face")}
        </span>
        <div className="relative h-[195px] w-[138px] overflow-hidden rounded-[1.4rem] border-[2.5px] border-accent/80 bg-night p-2 shadow-[0_14px_35px_color-mix(in_srgb,var(--accent)_30%,transparent)] sm:h-[210px] sm:w-[150px]">
          {clipId && (
            <video aria-hidden="true" src={`${BACKEND}/landing/demos/${clipId}/video`} autoPlay loop muted playsInline preload="metadata"
              className="absolute inset-0 size-full object-cover" />
          )}
          <span aria-hidden="true" className="absolute inset-0 bg-linear-to-b from-night/40 via-transparent to-night/80" />
          <span className="relative z-10 inline-flex items-center gap-1 rounded-full bg-accent px-1.5 py-0.5 font-mono text-[8px] font-bold text-white">
            <span aria-hidden="true" className="size-1 animate-pulse rounded-full bg-night-ink" />{t("auto916")}
          </span>
          {/* cadre de suivi du visage, coins en équerre */}
          {/* le cadre et ses coins clignotent, l'étiquette reste nette (contraste constant) */}
          <span aria-hidden="true" className="absolute inset-x-3 top-8 bottom-12 flex flex-col justify-between rounded-md p-1">
            <span className="absolute inset-0 animate-pulse rounded-md border border-night-accent/80" />
            <span className="flex animate-pulse justify-between"><i className="-mt-1 -ml-1 size-2 border-t-2 border-l-2 border-night-accent" /><i className="-mt-1 -mr-1 size-2 border-t-2 border-r-2 border-night-accent" /></span>
            <span className="relative flex justify-center"><b className="rounded bg-accent px-1.5 py-0.5 text-[7px] font-bold tracking-wider text-white uppercase">{t("aiTrack")}</b></span>
            <span className="flex animate-pulse justify-between"><i className="-mb-1 -ml-1 size-2 border-b-2 border-l-2 border-night-accent" /><i className="-mr-1 -mb-1 size-2 border-r-2 border-b-2 border-night-accent" /></span>
          </span>
        </div>
        <span className="ml-2 hidden items-center gap-1 rounded-md bg-scrim px-2 py-1 text-[10px] font-medium text-white sm:flex">
          <Scissors aria-hidden="true" className="size-3" />{t("autoCut")}
        </span>
      </div>
      <div className="relative z-10 flex items-center justify-between rounded-md border border-border bg-surface px-3 py-1.5 shadow-soft">
        <span className="flex items-center gap-1.5 text-[10px] font-semibold text-ink-muted"><Sparkles aria-hidden="true" className="size-3 text-accent-ink" />{t("subs")}</span>
        <span className="font-mono text-[9px] font-bold whitespace-nowrap text-accent-ink">{t("wordByWord")}</span>
      </div>
    </>
  );
}

/** Étape 3 : clip terminé et formats prêts qui s'allument tour à tour ; un curseur vient cliquer sur
 *  « Télécharger ». */
function ExportMock({ clipId, active, reduced }: { clipId?: number; active: boolean; reduced: boolean }) {
  const t = useTranslations("landing.how.mock");
  const loop = active && !reduced;
  const nets = [{ L: TikTokLogo, n: "TikTok" }, { L: InstagramLogo, n: "Reels" }, { L: YouTubeLogo, n: "Shorts" }];
  return (
    <div className="relative z-10 flex h-full w-full items-center gap-2.5 sm:gap-3">
      <div className="relative h-[200px] w-[96px] shrink-0 overflow-hidden rounded-[1.25rem] min-[360px]:h-[220px] min-[360px]:w-[110px] border-2 border-brand-fuchsia/80 bg-night p-1.5 shadow-[0_10px_28px_color-mix(in_srgb,var(--brand-fuchsia)_30%,transparent)] sm:h-[235px] sm:w-[120px]">
        {clipId && (
          <video aria-hidden="true" src={`${BACKEND}/landing/demos/${clipId}/video`} autoPlay loop muted playsInline preload="metadata"
            className="absolute inset-0 size-full object-cover" />
        )}
        <span aria-hidden="true" className="absolute inset-0 bg-linear-to-b from-night/50 via-transparent to-night/85" />
        <span className="relative z-10 inline-flex items-center gap-0.5 rounded-full bg-scrim px-1.5 py-0.5 text-[7.5px] font-bold text-white">
          <Sparkles aria-hidden="true" className="size-2" />{t("highlight")}
        </span>
        <span className="absolute right-1.5 bottom-1.5 left-1.5 z-10 rounded bg-brand-fuchsia px-1.5 py-0.5 text-center font-mono text-[7px] font-bold text-white">MP4 1080×1920</span>
      </div>
      <div className="relative flex h-[220px] min-w-0 flex-1 flex-col justify-between sm:h-[235px]">
        <div>
          <div className="mb-1.5 flex items-center justify-between">
            <span className="text-[9px] font-bold tracking-wider text-ink-muted uppercase">{t("formats")}</span>
            <span className="flex items-center gap-0.5 text-[9px] font-bold text-success-ink"><Check aria-hidden="true" className="size-2.5" />{t("readyShort")}</span>
          </div>
          <div className="flex flex-col gap-1.5">
            {nets.map(({ L, n }, i) => (
              <motion.div key={n} className="flex items-center justify-between gap-1 rounded-md border border-border bg-surface px-1.5 py-1.5 min-[360px]:px-2"
                animate={loop ? { borderColor: ["var(--border)", "var(--border)", "var(--success-ink)", "var(--success-ink)", "var(--border)"] } : {}}
                transition={{ duration: 4.6, repeat: loop ? Infinity : 0, times: [0, 0.44 + i * 0.04, 0.52 + i * 0.04, 0.88, 1] }}>
                <span className="flex items-center gap-1.5 text-[10px] font-semibold text-ink"><L className="size-3.5" />{n}</span>
                <span className="flex items-center gap-0.5 text-[9px] font-bold text-success-ink"><CheckCircle2 aria-hidden="true" className="size-2.5" />9:16</span>
              </motion.div>
            ))}
          </div>
        </div>
        <div className="relative mt-2">
          <motion.div className="w-full rounded-md bg-linear-to-r from-brand-fuchsia via-accent to-brand-indigo p-[1.5px] shadow-[0_8px_20px_color-mix(in_srgb,var(--brand-fuchsia)_35%,transparent)]"
            animate={loop ? { scale: [1, 1, 0.93, 1.02, 1, 1] } : {}}
            transition={{ duration: 4.6, repeat: loop ? Infinity : 0, times: [0, 0.38, 0.44, 0.54, 0.85, 1], ease: "easeInOut" }}>
            <span className="flex w-full items-center justify-center gap-1.5 rounded-[0.55rem] bg-accent px-2.5 py-2 text-[10.5px] font-bold text-white">
              <Download aria-hidden="true" className="size-3" />{t("download")}
            </span>
          </motion.div>
          {/* curseur qui vient cliquer sur le bouton, avec une onde au clic */}
          {loop && (
            <motion.span aria-hidden="true" className="pointer-events-none absolute right-6 bottom-1 z-30"
              animate={{ x: [35, 0, 0, 0, 25, 35], y: [30, -6, -6, -6, 18, 30], scale: [1, 1, 0.78, 1, 1, 1] }}
              transition={{ duration: 4.6, repeat: Infinity, times: [0, 0.36, 0.44, 0.54, 0.85, 1], ease: "easeInOut" }}>
              <svg viewBox="0 0 24 24" className="size-5 drop-shadow-lg"><path d="M3 3l7.5 18 2.5-6.5L19.5 12 3 3z" fill="var(--night-ink)" stroke="var(--night)" strokeWidth="1.8" strokeLinejoin="round" /></svg>
              <motion.span className="absolute -top-1 -left-1 size-4 rounded-full bg-brand-fuchsia/60"
                animate={{ opacity: [0, 0, 0.9, 0, 0], scale: [0.5, 0.5, 2.2, 2.5, 0] }}
                transition={{ duration: 4.6, repeat: Infinity, times: [0, 0.42, 0.45, 0.6, 1] }} />
            </motion.span>
          )}
        </div>
      </div>
    </div>
  );
}

