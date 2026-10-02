import type { Metadata } from "next";
import { cookies } from "next/headers";
import { getTranslations, setRequestLocale } from "next-intl/server";
import DemoClip from "@/components/app/DemoClip";
import LocaleSwitcher from "@/components/app/LocaleSwitcher";
import Logo from "@/components/app/Logo";
import ThemeToggle from "@/components/app/ThemeToggle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { BRAND } from "@/config/brand";
import { getLanding, getUser } from "@/lib/session";
import { THEME_COOKIE, type ThemeChoice } from "@/lib/theme";

type Props = { params: Promise<{ locale: string }> };

const STEPS = ["link", "cut", "edit"] as const;
const FEATURES = ["framing", "subtitles", "editor", "campaign"] as const;
const THEMES: ThemeChoice[] = ["light", "dark", "system"];

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "landing" });
  return { description: t("description") };
}

export default async function Home({ params }: Props) {
  const locale = (await params).locale as Locale;
  setRequestLocale(locale);
  const [landing, user, jar, t, tc] = await Promise.all([
    getLanding(), getUser().catch(() => null), cookies(), getTranslations("landing"), getTranslations("common"),
  ]);
  const product = BRAND.name;
  const theme = THEMES.find((x) => x === jar.get(THEME_COOKIE)?.value) ?? "system";
  const demo = landing.demo.slice(0, 3);
  return (
    <div className="min-h-dvh bg-canvas text-ink">
      <header className="mx-auto flex max-w-6xl items-center justify-between gap-2 px-4 py-3 md:px-6">
        <Link href="/" aria-label={product} className="rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-focus"><span className="sm:hidden"><Logo compact /></span><span className="hidden sm:inline-flex"><Logo /></span></Link>
        <nav aria-label={t("navLabel")} className="flex items-center gap-1 sm:gap-2">
          <LocaleSwitcher label={tc("language")} signedIn={!!user} />
          <ThemeToggle initial={theme} labels={{ trigger: tc("theme"), light: tc("themeLight"), dark: tc("themeDark"), system: tc("themeSystem") }} />
          <Button asChild variant="ghost" className="px-3 sm:px-5">
            {user ? <Link href="/app">{t("myClips")}</Link> : <Link href="/connexion">{t("login")}</Link>}
          </Button>
        </nav>
      </header>

      <main>
        <section className="bg-gradient-to-b from-accent-soft to-transparent">
          <div className="mx-auto max-w-4xl px-4 pt-14 pb-8 text-center md:px-6 md:pt-20">
            <h1 className="font-heading text-[clamp(2rem,6vw,3.75rem)] leading-[1.05] font-bold tracking-tight text-balance">
              {t.rich("heroTitle", { em: (chunks) => <em className="not-italic text-accent-ink">{chunks}</em> })}
            </h1>
            <p className="mx-auto mt-5 max-w-xl text-lg text-ink-muted">{t("heroText", { product })}</p>
            <div className="mt-8 flex flex-wrap justify-center gap-3">
              <Button asChild size="lg">
                {user ? <Link href="/app">{t("ctaOpen")}</Link> : <Link href="/inscription">{t("ctaSignup")}</Link>}
              </Button>
              {demo.length > 0 && <Button asChild size="lg" variant="outline"><a href="#demo">{t("ctaDemo")}</a></Button>}
            </div>
          </div>
        </section>

        {demo.length > 0 && (
          <section id="demo" aria-label={t("demoLabel")} data-scroll-x
            className="flex snap-x snap-mandatory gap-4 overflow-x-auto px-4 py-6 md:px-6">
            {demo.map((c) => <DemoClip key={c.id} id={c.id} title={c.title} />)}
          </section>
        )}

        <section className="mx-auto max-w-6xl px-4 pt-14 md:px-6" aria-labelledby="steps-title">
          <h2 id="steps-title" className="mb-5 font-heading text-3xl font-bold tracking-tight">{t("stepsTitle")}</h2>
          <ol className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {STEPS.map((k, i) => (
              <li key={k} className="rounded-xl border border-border bg-surface p-5">
                <span className="inline-grid size-8 place-items-center rounded-full bg-accent font-bold text-white">{i + 1}</span>
                <h3 className="mt-3 mb-1.5 font-heading text-lg font-bold">{t(`steps.${k}.title`)}</h3>
                <p className="text-ink-muted">{t(`steps.${k}.text`)}</p>
              </li>
            ))}
          </ol>
        </section>

        <section className="mx-auto max-w-6xl px-4 pt-14 md:px-6" aria-labelledby="features-title">
          <h2 id="features-title" className="mb-5 font-heading text-3xl font-bold tracking-tight">{t("featuresTitle")}</h2>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {FEATURES.map((k) => (
              <div key={k} className="rounded-xl border border-border bg-surface p-5">
                <h3 className="mb-1.5 flex flex-wrap items-center gap-2 font-heading text-lg font-bold">
                  {t(`features.${k}.title`)}
                  {k === "campaign" && <Badge variant="secondary">{t("soon")}</Badge>}
                </h3>
                <p className="text-ink-muted">{t(`features.${k}.text`)}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-4 pt-14 md:px-6" aria-labelledby="pricing-title">
          <h2 id="pricing-title" className="mb-5 flex flex-wrap items-center gap-3 font-heading text-3xl font-bold tracking-tight">
            {t("pricingTitle")} <Badge variant="secondary">{t("beta")}</Badge>
          </h2>
          <p className="mb-5 text-ink-muted">{t("pricingNote")}</p>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {landing.plans.map((p) => (
              <div key={p.name} className="flex flex-col gap-1.5 rounded-xl border border-border bg-surface p-5">
                <h3 className="font-heading text-lg font-bold">{p.name}</h3>
                <p className="font-heading text-3xl font-bold">{p.price_eur} €<span className="text-sm font-normal text-ink-muted">{t("perMonth")}</span></p>
                <p className="text-ink-muted">{t("credits", { count: p.credits })}</p>
                <Button asChild variant="outline" className="mt-3"><Link href="/inscription">{t("start")}</Link></Button>
              </div>
            ))}
          </div>
        </section>
      </main>

      <footer className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 pt-14 pb-8 text-sm text-ink-muted md:px-6">
        <span>{t("footer", { product, year: new Date().getFullYear() })}</span>
        <LocaleSwitcher label={tc("language")} signedIn={!!user} />
      </footer>
    </div>
  );
}
