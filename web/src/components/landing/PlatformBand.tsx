import { useTranslations } from "next-intl";
import { InstagramLogo, TikTokLogo, TwitchLogo, YouTubeLogo } from "./BrandLogos";

const ITEMS = [
  { key: "tiktok", Logo: TikTokLogo }, { key: "shorts", Logo: YouTubeLogo }, { key: "reels", Logo: InstagramLogo },
  { key: "twitch", Logo: TwitchLogo }, { key: "youtube", Logo: YouTubeLogo },
] as const;

/** Bandeau qui défile : les formats visés et les sources acceptées (la seconde moitié, identique, boucle le
 *  défilement et est cachée aux lecteurs d'écran). En pause au survol ; immobile si les animations sont réduites. */
export default function PlatformBand() {
  const t = useTranslations("landing.band");
  const row = (hidden: boolean) => (
    <ul aria-hidden={hidden || undefined} className="flex shrink-0 items-center gap-4 pr-4">
      {[...ITEMS, ...ITEMS].map(({ key, Logo }, i) => (
        <li key={`${key}${i}`}
          className="flex items-center gap-3 rounded-lg border border-border bg-surface px-5 py-3 shadow-soft">
          <Logo className="size-7 text-ink" />
          <span className="flex flex-col leading-tight">
            <span className="text-sm font-semibold whitespace-nowrap">{t(`items.${key}.name`)}</span>
            <span className="text-xs whitespace-nowrap text-ink-faint">{t(`items.${key}.tag`)}</span>
          </span>
        </li>
      ))}
    </ul>
  );
  return (
    <section aria-label={t("label")} className="border-y border-border bg-surface/60 py-10">
      <p className="px-4 text-center text-xs font-semibold tracking-wider text-ink-faint uppercase">{t("title")}</p>
      <div className="landing-marquee relative mt-6 overflow-hidden">
        <div className="landing-marquee-track flex w-max">{row(false)}{row(true)}</div>
        <div aria-hidden="true" className="pointer-events-none absolute inset-y-0 left-0 w-16 bg-linear-to-r from-canvas to-transparent sm:w-40" />
        <div aria-hidden="true" className="pointer-events-none absolute inset-y-0 right-0 w-16 bg-linear-to-l from-canvas to-transparent sm:w-40" />
      </div>
    </section>
  );
}
