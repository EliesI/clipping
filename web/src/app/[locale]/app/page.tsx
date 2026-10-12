import type { Metadata } from "next";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { ArrowRight, CheckCircle2, Coins, Film, Infinity as InfinityIcon, Upload } from "lucide-react";
import AddVideoButton from "@/components/app/video/AddVideoButton";
import ReleaseDialog from "@/components/app/changelog/ReleaseDialog";
import EmptyState from "@/components/app/EmptyState";
import PageHeader from "@/components/app/PageHeader";
import RecentClipsTable from "@/components/app/RecentClipsTable";
import StatCard from "@/components/app/StatCard";
import { Button } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { type Balance, hoursLabel } from "@/lib/billing";
import type { MeVideo } from "@/lib/backoffice";
import type { ChangelogPage } from "@/lib/changelog";
import { recentClips, summary } from "@/lib/clips";
import { apiGet, sessionUser } from "@/lib/session";
import { shownName } from "@/lib/username";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getTranslations({ locale: (await params).locale as Locale, namespace: "dashboard" });
  return { title: t("title") };
}

// session vérifiée à chaque navigation par apiGet / sessionUser (la garde de app/layout.tsx ne tourne qu'au chargement)
export default async function Dashboard({ params }: Props) {
  const { locale } = await params;
  setRequestLocale(locale as Locale);
  const [{ data }, { data: balance }, user, t, ts, { data: notes }] = await Promise.all([
    apiGet<MeVideo[]>("/me/videos"), apiGet<Balance>("/billing/balance"), sessionUser(), getTranslations("dashboard"), getTranslations("status"),
    apiGet<ChangelogPage>(`/me/changelog?locale=${locale}`),
  ]);
  const videos = data ?? [];
  const { total, ready } = summary(videos);
  const recent = recentClips(videos, 8);
  return (
    <div className="flex flex-col gap-6 lg:gap-8">
      {/* dernière version des notes pas encore vue : fenêtre à l'arrivée */}
      {notes?.unseen && notes.releases[0] && <ReleaseDialog release={notes.releases[0]} />}
      {/* « Bonjour {nom affiché} », sinon « Bonjour @pseudo » */}
      <PageHeader title={user ? t("greeting", { name: shownName(user) }) : t("title")} description={t("subtitle")} actions={<AddVideoButton />} />
      {/* dashboard-01 « section-cards » : 3 colonnes dès que la zone de contenu fait 42 rem */}
      <section className="grid grid-cols-1 gap-4 @2xl/main:grid-cols-3" aria-label={t("title")}>
        <StatCard label={t("statClips")} value={String(total)} icon={Film}
          badge={t("statClipsBadge", { count: videos.length })} footer={t("statClipsFoot")} />
        <StatCard label={t("statReady")} value={String(ready)} icon={CheckCircle2}
          badge={t("statReadyBadge", { pct: total ? Math.round((ready / total) * 100) : 0 })} footer={t("statReadyFoot")} />
        {balance && !balance.unlimited ? (
          // clips restants en grand, heures de rediff dans le badge, part des packs (jamais remise à zéro) en pied
          <StatCard label={t("statCredits")} value={t("clipsValue", { count: balance.clips.total })} icon={Coins}
            badge={t("hoursBadge", { hours: hoursLabel(balance.minutes.total) })}
            footer={t("balancePacks", { clips: balance.clips.pack, hours: hoursLabel(balance.minutes.pack) })} />
        ) : (
          <StatCard label={t("statCredits")} value={t("creditsValue")} icon={InfinityIcon}
            badge={t("creditsBadge")} footer={t("creditsFoot")} />
        )}
      </section>
      {recent.length === 0 ? (
        <EmptyState icon={Upload} title={t("emptyTitle")} description={t("emptyText")} action={<AddVideoButton fromUrl={false} />} />
      ) : (
        <section className="flex flex-col gap-3" aria-labelledby="recent-title">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="recent-title" className="font-heading text-lg font-semibold text-ink">{t("recent")}</h2>
            <Button asChild variant="ghost" size="sm">
              <Link href="/app/clips">{t("seeAll")}<ArrowRight aria-hidden="true" /></Link>
            </Button>
          </div>
          <RecentClipsTable clips={recent} labels={{
            caption: t("recent"), clip: t("colClip"), status: t("colStatus"), duration: t("colDuration"),
            edited: t("colEdited"), action: t("colAction"), yes: t("yes"), no: t("no"), open: t("open"),
            noThumb: t("noThumb"),
            statuses: { ready: ts("ready"), rendering: ts("rendering"), failed: ts("failed"), to_review: ts("to_review") },
            openClip: Object.fromEntries(recent.map((c) => [c.id, t("openClip", { title: c.title })])),
          }} />
        </section>
      )}
    </div>
  );
}
