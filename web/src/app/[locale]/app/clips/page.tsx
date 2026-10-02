import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { Film, SearchX } from "lucide-react";
import ClipCard from "@/components/app/ClipCard";
import EmptyState from "@/components/app/EmptyState";
import PageHeader from "@/components/app/PageHeader";
import { Button } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { type MeVideo, formatDuration } from "@/lib/backoffice";
import { CLIP_FILTERS, countByFilter, filterClips, parseFilter } from "@/lib/clips";
import { apiGet } from "@/lib/session";
import { cn } from "@/lib/utils";

type Props = { params: Promise<{ locale: string }>; searchParams: Promise<{ etat?: string | string[] }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "clips" });
  return { title: t("title") };
}

// accès garanti par app/layout.tsx (requireUser)
export default async function MyClips({ params, searchParams }: Props) {
  setRequestLocale((await params).locale as Locale);
  const filter = parseFilter((await searchParams).etat);
  const [{ data }, t, ts] = await Promise.all([apiGet<MeVideo[]>("/me/videos"), getTranslations("clips"), getTranslations("status")]);
  const videos = data ?? [];
  const counts = countByFilter(videos);
  const shown = filterClips(videos, filter);
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("subtitle", { count: counts.all })} />
      {videos.length === 0 ? (
        <EmptyState icon={Film} title={t("emptyTitle")} description={t("emptyText")} />
      ) : (
        <>
          <nav aria-label={t("filterLabel")}>
            <ul className="flex flex-wrap gap-2">
              {CLIP_FILTERS.map((f) => (
                <li key={f}>
                  <Link href={f === "all" ? "/app/clips" : { pathname: "/app/clips", query: { etat: f } }}
                    aria-current={f === filter ? "page" : undefined}
                    className={cn("inline-flex min-h-10 items-center gap-2 rounded-full border px-4 text-sm font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-focus md:min-h-9",
                      f === filter ? "border-transparent bg-accent-soft text-accent-ink" : "border-border-strong text-ink-muted hover:bg-surface-raised hover:text-ink")}>
                    {t(`filters.${f}`)}
                    <span className="text-xs tabular-nums opacity-80">{counts[f]}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
          {shown.length === 0 ? (
            <EmptyState icon={SearchX} title={t("noMatchTitle")} description={t("noMatchText")}
              action={<Button asChild variant="outline"><Link href="/app/clips">{t("showAll")}</Link></Button>} />
          ) : shown.map((v) => (
            <section key={v.id} className="flex flex-col gap-3" aria-labelledby={`video-${v.id}`}>
              <header className="min-w-0">
                <h2 id={`video-${v.id}`} className="font-heading text-lg font-bold break-words text-ink">{v.title ?? t("video", { id: v.id })}</h2>
                <p className="text-sm break-words text-ink-muted">
                  {[v.channel, formatDuration(v.duration_s), t("clipCount", { count: v.clips.length })].filter(Boolean).join(" · ")}
                </p>
              </header>
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
                {v.clips.map((c) => (
                  <ClipCard key={c.id} clip={c} href={{ pathname: "/app/clips/[id]", params: { id: c.id } }}
                    labels={{ edited: t("edited"), status: ts(c.status) }} />
                ))}
              </div>
            </section>
          ))}
        </>
      )}
    </div>
  );
}
