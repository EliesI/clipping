import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { Film, SearchX } from "lucide-react";
import ActivityWatcher from "@/components/app/ActivityWatcher";
import ProgressWatcher from "@/components/app/progress/ProgressWatcher";
import AddVideoButton from "@/components/app/video/AddVideoButton";
import ClipGroups from "@/components/app/clips/ClipGroups";
import EmptyState from "@/components/app/EmptyState";
import PageHeader from "@/components/app/PageHeader";
import { Button } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import type { MeVideo } from "@/lib/backoffice";
import { CLIP_FILTERS, countByFilter, groupByOrigin, nowMs, parseFilter } from "@/lib/clips";
import { apiGet } from "@/lib/session";
import { isIdle, type Progress } from "@/lib/progress";
import { cn } from "@/lib/utils";

type Props = {
  params: Promise<{ locale: string }>;
  searchParams: Promise<{ etat?: string | string[]; ajouter?: string | string[]; clip?: string | string[] }>;
};

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "clips" });
  return { title: t("title") };
}

// session vérifiée à chaque navigation par apiGet / sessionUser (la garde de app/layout.tsx ne tourne qu'au chargement)
export default async function MyClips({ params, searchParams }: Props) {
  setRequestLocale((await params).locale as Locale);
  const sp = await searchParams;
  const filter = parseFilter(sp.etat);
  const ajouter = Array.isArray(sp.ajouter) ? sp.ajouter[0] : sp.ajouter;
  const clipParam = Array.isArray(sp.clip) ? sp.clip[0] : sp.clip;
  const openClip = clipParam && /^\d+$/.test(clipParam) ? Number(clipParam) : null;
  const [{ data }, { data: progress }, t, ts] = await Promise.all([apiGet<MeVideo[]>("/me/videos"),
    apiGet<Progress>("/me/progress"), getTranslations("clips"), getTranslations("status")]);
  const all = data ?? [];
  // recherche de moments en cours ou à choisir : bloc à part ; vidéo dont les moments sont choisis (sans clip) :
  // masquée, ses clips arrivent avec les passages
  const pending = all.filter((v) => v.state === "preanalyzing" || v.state === "choosing");
  const videos = all.filter((v) => !pending.includes(v));
  const counts = countByFilter(videos);
  // une section par vidéo d'origine (les passages de l'écran de choix regroupés), clips rendus seulement
  const groups = groupByOrigin(videos, filter);
  const working = pending.some((v) => v.state === "preanalyzing")
    || all.some((v) => v.state === "queued" || v.state === "processing" || v.clips.some((c) => c.status === "rendering"));
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title={t("title")} description={t("subtitle", { count: counts.all })} actions={<AddVideoButton defaultOpen={ajouter === "1"} />} />
      {/* lots et recherches en cours : avancement détaillé ; reste (rendus à la demande) : indicateur léger */}
      {progress && !isIdle(progress) && <ProgressWatcher initial={progress} />}
      {/* rendu à la demande (éditeur) : il n'entre dans aucun lot, l'indicateur léger rafraîchit la page à la fin */}
      {working && (isIdle(progress ?? null) || all.some((v) => v.clips.some((c) => c.status === "rendering"))) && <ActivityWatcher />}
      {pending.length > 0 && (
        <section aria-labelledby="pending-title" className="flex flex-col gap-3">
          <h2 id="pending-title" className="font-heading text-base font-semibold text-ink">{t("pendingTitle")}</h2>
          <ul className="flex flex-col gap-2">
            {pending.map((v) => (
              <li key={v.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface p-3">
                <div className="min-w-0">
                  <p className="font-medium break-words text-ink">{v.title ?? t("video", { id: v.id })}</p>
                  <p className="text-sm text-ink-muted">{v.state === "choosing" ? t("pendingChoose") : t("pendingSearch")}</p>
                </div>
                <Button asChild variant={v.state === "choosing" ? "primary" : "outline"} size="sm">
                  <Link href={{ pathname: "/app/videos/[id]/moments", params: { id: v.id } }}>{t("pendingOpen")}</Link>
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {videos.length === 0 && pending.length === 0 ? (
        <EmptyState icon={Film} title={t("emptyTitle")} description={t("emptyText")} action={<AddVideoButton fromUrl={false} />} />
      ) : (
        <>
          {/* filtres : contrôle segmenté au style des Tabs shadcn ; ce sont des liens (état dans l'adresse, ?etat=) */}
          <nav aria-label={t("filterLabel")} data-scroll-x className="scrollbar-none -mx-4 overflow-x-auto px-4 md:mx-0 md:px-0">
            <ul className="inline-flex w-max items-center gap-1 rounded-lg bg-surface-raised p-1">
              {CLIP_FILTERS.map((f) => (
                <li key={f}>
                  <Link href={f === "all" ? "/app/clips" : { pathname: "/app/clips", query: { etat: f } }}
                    aria-current={f === filter ? "page" : undefined}
                    className={cn("inline-flex min-h-10 items-center gap-2 rounded-md px-3 text-sm font-medium whitespace-nowrap outline-none transition-colors focus-visible:ring-2 focus-visible:ring-focus md:min-h-8",
                      f === filter ? "bg-surface text-ink shadow-sm" : "text-ink-muted hover:text-ink")}>
                    {t(`filters.${f}`)}
                    <span className={cn("rounded-full px-1.5 text-xs tabular-nums", f === filter ? "bg-surface-raised text-ink-muted" : "text-ink-muted")}>{counts[f]}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
          {groups.length === 0 ? (
            <EmptyState icon={SearchX} title={t("noMatchTitle")} description={t("noMatchText")}
              action={<Button asChild variant="outline"><Link href="/app/clips">{t("showAll")}</Link></Button>} />
          ) : <ClipGroups groups={groups} now={nowMs()} openClip={openClip} statusLabels={Object.fromEntries((["ready", "to_review", "rendering", "failed"] as const).map((k) => [k, ts(k)]))} />}
        </>
      )}
    </div>
  );
}
