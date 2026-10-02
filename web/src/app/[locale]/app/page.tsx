import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { ArrowRight, CheckCircle2, Film, HelpCircle, Infinity as InfinityIcon, Upload } from "lucide-react";
import ClipCard from "@/components/app/ClipCard";
import EmptyState from "@/components/app/EmptyState";
import PageHeader from "@/components/app/PageHeader";
import StatCard from "@/components/app/StatCard";
import { Button } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import type { MeVideo } from "@/lib/backoffice";
import { recentClips, summary } from "@/lib/clips";
import { apiGet, getUser } from "@/lib/session";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "dashboard" });
  return { title: t("title") };
}

// accès garanti par app/layout.tsx (requireUser)
export default async function Dashboard({ params }: Props) {
  setRequestLocale((await params).locale as Locale);
  const [user, { data }, t, tc, ts, tn] = await Promise.all([
    getUser(), apiGet<MeVideo[]>("/me/videos"), getTranslations("dashboard"), getTranslations("clips"),
    getTranslations("status"), getTranslations("nav"),
  ]);
  const videos = data ?? [];
  const { total, ready } = summary(videos);
  const recent = recentClips(videos, 6);
  const name = user?.email.split("@")[0] ?? "";
  return (
    <div className="flex flex-col gap-8">
      <PageHeader title={t("greeting", { name })} description={t("subtitle")} />
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <StatCard label={t("statClips")} value={String(total)} icon={Film} />
        <StatCard label={t("statReady")} value={String(ready)} icon={CheckCircle2} />
        <StatCard label={t("statCredits")} value={t("creditsValue")} hint={t("creditsHint")} icon={InfinityIcon} />
      </section>
      {recent.length === 0 ? (
        <EmptyState icon={Upload} title={t("emptyTitle")} description={t("emptyText")} />
      ) : (
        <section className="flex flex-col gap-4" aria-labelledby="recent-title">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="recent-title" className="font-heading text-lg font-bold text-ink">{t("recent")}</h2>
            <Button asChild variant="link" size="sm"><Link href="/app/clips">{t("seeAll")}<ArrowRight aria-hidden="true" /></Link></Button>
          </div>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
            {recent.map((c) => (
              <ClipCard key={c.id} clip={c} href={{ pathname: "/app/clips/[id]", params: { id: c.id } }}
                labels={{ edited: tc("edited"), status: ts(c.status) }} />
            ))}
          </div>
        </section>
      )}
      <section className="flex flex-col gap-4" aria-labelledby="shortcuts-title">
        <h2 id="shortcuts-title" className="font-heading text-lg font-bold text-ink">{t("shortcuts")}</h2>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {([["/app/clips", Film, tn("clips"), t("shortcutClips")], ["/app/help", HelpCircle, tn("help"), t("shortcutHelp")]] as const)
            .map(([href, Icon, title, text]) => (
              <Link key={href} href={href}
                className="flex min-w-0 items-start gap-3 rounded-lg border border-border bg-surface p-4 shadow-soft outline-none transition-colors hover:border-border-strong focus-visible:ring-2 focus-visible:ring-focus">
                <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent-ink">
                  <Icon className="size-5" aria-hidden="true" />
                </span>
                <span className="flex min-w-0 flex-col gap-1">
                  <span className="font-medium text-ink">{title}</span>
                  <span className="text-sm text-ink-muted">{text}</span>
                </span>
              </Link>
            ))}
        </div>
      </section>
    </div>
  );
}
