import type { Metadata } from "next";
import { cache } from "react";
import { notFound } from "next/navigation";
import { getFormatter, getTranslations, setRequestLocale } from "next-intl/server";
import { ArrowLeft, Download, Pencil, VideoOff } from "lucide-react";
import CopyButton from "@/components/app/CopyButton";
import EditorLink from "@/components/app/EditorLink";
import StatusBadge from "@/components/app/StatusBadge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { BACKEND } from "@/lib/api";
import { type MeClip, formatDuration } from "@/lib/backoffice";
import { apiGet } from "@/lib/session";

type Props = { params: Promise<{ locale: string; id: string }> };

// une seule requête par rendu pour la page et ses métadonnées ; null : clip absent ou d'un autre compte (404 de l'API)
const fetchClip = cache(async (id: string): Promise<MeClip | null> => {
  if (!/^\d+$/.test(id)) return null;
  const { status, data } = await apiGet<MeClip>(`/me/clips/${id}`);
  return status === 200 ? data : null;
});

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const clip = await fetchClip((await params).id);
  return clip ? { title: clip.title } : {};
}

function TextRow({ label, text, copy }: { label: string; text: string; copy: { copy: string; copied: string; failed: string } }) {
  return (
    <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:gap-4">
      <div className="min-w-0 flex-1">
        <p className="text-xs font-medium text-ink-faint">{label}</p>
        <p className="text-sm break-words whitespace-pre-line text-ink">{text}</p>
      </div>
      <CopyButton text={text} labels={copy} />
    </div>
  );
}

// session vérifiée à chaque navigation par apiGet / sessionUser (la garde de app/layout.tsx ne tourne qu'au chargement)
export default async function ClipPage({ params }: Props) {
  const { locale, id } = await params;
  setRequestLocale(locale as Locale);
  const [clip, t, ts, format] = await Promise.all([
    fetchClip(id), getTranslations("clip"), getTranslations("status"), getFormatter(),
  ]);
  if (!clip) notFound();
  const src = clip.render_url ? `${BACKEND}${clip.render_url}` : null;
  const copy = { copy: t("copy"), copied: t("copied"), failed: t("copyFailed") };
  const platform = (p: string) => (t.has(`platforms.${p}` as "platforms.tiktok") ? t(`platforms.${p}` as "platforms.tiktok") : p);
  return (
    <div className="flex flex-col gap-6">
      <Button asChild variant="ghost" size="sm" className="self-start">
        <Link href="/app/clips"><ArrowLeft aria-hidden="true" />{t("back")}</Link>
      </Button>
      <div className="grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,24rem)_minmax(0,1fr)]">
        <div className="mx-auto flex w-full max-w-sm flex-col gap-3">
          {src ? (
            <>
              <video src={src} controls playsInline preload="metadata" aria-label={t("player")}
                className="aspect-[9/16] w-full rounded-lg border border-border bg-surface-raised" />
              <Button asChild variant="outline"><a href={`${src}&download=1`} download><Download aria-hidden="true" />{t("download")}</a></Button>
            </>
          ) : (
            <div className="flex aspect-[9/16] w-full flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border-strong bg-surface-raised text-sm text-ink-muted">
              <VideoOff className="size-6" aria-hidden="true" />{clip.expired ? t("expired") : t("noRender")}
            </div>
          )}
        </div>
        <div className="flex min-w-0 flex-col gap-6">
          <header className="flex flex-col gap-3">
            <h1 className="font-heading text-2xl font-bold break-words text-ink">{clip.title}</h1>
            <div className="flex flex-wrap items-center gap-2 text-sm text-ink-muted">
              <StatusBadge status={clip.status} label={ts(clip.status)} />
              <span className="min-w-0 break-words">
                {[clip.video.title ?? t("video", { id: clip.video.id }), formatDuration(clip.duration)].filter(Boolean).join(" · ")}
              </span>
            </div>
            {!clip.expired && (
              <Button asChild className="self-start">
                {/* chargement complet (en-têtes COEP/COOP de l'éditeur), pas de navigation client */}
                <EditorLink clipId={clip.id} locale={locale as Locale}><Pencil aria-hidden="true" />{t("edit")}</EditorLink>
              </Button>
            )}
          </header>
          {Object.keys(clip.metadata).length > 0 && (
            <section className="flex flex-col gap-4" aria-labelledby="texts-title">
              <h2 id="texts-title" className="font-heading text-lg font-bold text-ink">{t("texts")}</h2>
              {Object.entries(clip.metadata).map(([p, m]) => (
                <Card key={p} className="gap-4 py-5">
                  <CardHeader className="px-5"><CardTitle><h3>{platform(p)}</h3></CardTitle></CardHeader>
                  <CardContent className="flex flex-col gap-4 px-5">
                    {m.title && <TextRow label={t("fieldTitle")} text={m.title} copy={copy} />}
                    <TextRow label={t("fieldDescription")} text={m.description} copy={copy} />
                    {m.hashtags.length > 0 && <TextRow label={t("fieldHashtags")} text={m.hashtags.join(" ")} copy={copy} />}
                  </CardContent>
                </Card>
              ))}
            </section>
          )}
          <Card className="gap-3 py-5">
            <CardHeader className="px-5"><CardTitle><h2>{t("qa")}</h2></CardTitle></CardHeader>
            <CardContent className="flex flex-col gap-2 px-5 text-sm">
              <p className="text-ink">
                {clip.qa_score != null
                  ? t("qaScore", { score: format.number(clip.qa_score, { minimumFractionDigits: 1, maximumFractionDigits: 1 }) })
                  : t("qaNone")}
              </p>
              {clip.hook && (
                <div>
                  <p className="text-xs font-medium text-ink-faint">{t("hook")}</p>
                  <p className="break-words text-ink-muted">{clip.hook}</p>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
