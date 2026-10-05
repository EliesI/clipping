import { useTranslations } from "next-intl";
import { Captions, Crop, Link2, ListChecks, type LucideIcon, ScanFace, Sparkles, SlidersHorizontal } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { TwitchLogo, YouTubeLogo } from "./BrandLogos";
import Reveal from "./Reveal";
import SectionHeading from "./SectionHeading";
import SubtitleStyles from "./SubtitleStyles";

type Key = "moments" | "framing" | "subtitles" | "editor" | "sources" | "campaign";

/** Cartes de la grille « bento » : 7 + 5 colonnes, puis 4 + 4 + 4, puis une bande pleine largeur. */
export const FEATURES: { key: Key; icon: LucideIcon; span: string; soon?: boolean }[] = [
  { key: "moments", icon: Sparkles, span: "lg:col-span-7" },
  { key: "framing", icon: Crop, span: "lg:col-span-5" },
  { key: "subtitles", icon: Captions, span: "lg:col-span-4" },
  { key: "editor", icon: SlidersHorizontal, span: "lg:col-span-4" },
  { key: "sources", icon: Link2, span: "lg:col-span-4" },
  { key: "campaign", icon: ListChecks, span: "lg:col-span-12", soon: true },
];

// hauteurs de la forme d'onde (déterministes) ; la zone du moment fort est mise en avant
const BARS = Array.from({ length: 44 }, (_, i) => 22 + Math.round(38 * Math.abs(Math.sin(i * 1.7) * Math.cos(i * 0.6))));
const HOT = [18, 30];

export default function Features() {
  const t = useTranslations("landing.features");
  return (
    <section id="features" aria-labelledby="features-title" className="scroll-mt-20">
      <div className="mx-auto max-w-6xl px-4 py-16 md:px-6 md:py-24">
        <SectionHeading id="features-title" eyebrow={t("eyebrow")} title={t("title")} text={t("text")} />
        <ul className="mt-12 grid gap-5 sm:grid-cols-2 lg:grid-cols-12">
          {FEATURES.map(({ key, icon: Icon, span, soon }, i) => (
            <Reveal as="li" key={key} delay={0.05 * i}
              className={cn("relative flex flex-col overflow-hidden rounded-lg border border-border bg-surface p-6 sm:p-7", span,
                key === "campaign" && "sm:col-span-2 lg:flex-row lg:items-center lg:gap-8")}>
              <span aria-hidden="true" className="pointer-events-none absolute -top-16 -right-16 size-48 rounded-full bg-accent/10 blur-3xl" />
              <div className={cn(key === "campaign" && "lg:flex-1")}>
                <span aria-hidden="true" className="grid size-10 place-items-center rounded-md bg-accent-soft text-accent-ink">
                  <Icon className="size-5" />
                </span>
                <h3 className="mt-5 flex flex-wrap items-center gap-2 font-heading text-lg font-semibold">
                  {t(`items.${key}.title`)}
                  {soon && <Badge variant="secondary">{t("soon")}</Badge>}
                </h3>
                <p className="mt-2 text-sm text-ink-muted">{t(`items.${key}.text`)}</p>
              </div>
              {key !== "campaign" && <div className="mt-6 min-h-44 flex-1"><Mock k={key} /></div>}
            </Reveal>
          ))}
        </ul>
      </div>
    </section>
  );
}

function Mock({ k }: { k: Key }) {
  const t = useTranslations("landing.features.mock");
  if (k === "moments") return (
    <div className="flex h-full flex-col justify-between rounded-md border border-border bg-surface-raised p-4">
      <div className="flex items-center justify-between text-xs">
        <span className="font-semibold text-ink-muted">{t("analysis")}</span>
        <span className="rounded-full bg-accent-soft px-2 py-0.5 font-semibold text-accent-ink">{t("peak")}</span>
      </div>
      <div aria-hidden="true" className="mt-4 flex h-20 items-end gap-[3px]">
        {BARS.map((h, i) => (
          <span key={i} style={{ height: `${h}%` }}
            className={cn("flex-1 rounded-full", i >= HOT[0] && i <= HOT[1] ? "animate-pulse bg-accent" : "bg-border-strong/50")} />
        ))}
      </div>
      <div className="mt-3 flex justify-between font-mono text-[11px] text-ink-faint"><span>00:00</span><span>{t("hookAt")}</span><span>2:14:00</span></div>
    </div>
  );
  if (k === "framing") return (
    <div className="grid h-full place-items-center rounded-md border border-border bg-surface-raised p-4">
      <div className="relative aspect-[9/16] h-44 rounded-[1rem] border-2 border-accent bg-linear-to-b from-accent-soft to-surface shadow-soft">
        <span aria-hidden="true" className="absolute top-[24%] left-1/2 size-12 -translate-x-1/2 animate-pulse rounded-md border-2 border-accent" />
        <ScanFace aria-hidden="true" className="absolute top-[28%] left-1/2 size-8 -translate-x-1/2 text-accent-ink" />
        <span className="absolute bottom-2 left-1/2 -translate-x-1/2 rounded-full bg-scrim px-2 py-0.5 text-[10px] whitespace-nowrap text-white">{t("tracking")}</span>
      </div>
    </div>
  );
  if (k === "subtitles") return <SubtitleStyles />;
  if (k === "editor") return (
    <div className="flex h-full flex-col justify-center gap-3 rounded-md border border-border bg-surface-raised p-4">
      <div className="flex justify-between font-mono text-[11px] text-ink-faint"><span>00:15</span><span>00:45</span></div>
      <div className="relative h-10 rounded-md bg-border/60">
        <span className="absolute inset-y-0 left-[22%] right-[30%] rounded-md border-2 border-accent bg-accent/15">
          <span className="absolute inset-y-1 -left-1 w-1.5 rounded-full bg-accent" />
          <span className="absolute inset-y-1 -right-1 w-1.5 rounded-full bg-accent" />
        </span>
      </div>
      <p className="text-xs text-ink-muted">{t("editor")}</p>
    </div>
  );
  return (
    <div className="flex h-full flex-wrap content-center gap-2 rounded-md border border-border bg-surface-raised p-4">
      {[{ L: YouTubeLogo, n: "YouTube" }, { L: TwitchLogo, n: t("vod") }].map(({ L, n }) => (
        <span key={n} className="inline-flex min-h-10 items-center gap-2 rounded-full border border-border bg-surface px-3 text-sm">
          <L className="size-4" />{n}
        </span>
      ))}
      <span className="inline-flex min-h-10 items-center gap-2 rounded-full border border-border bg-surface px-3 text-sm">{t("file")}</span>
    </div>
  );
}
