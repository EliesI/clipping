"use client";
// Détail d'un clip (fenêtre de « Mes clips ») : lecture et téléchargement du rendu, statut, retouche dans l'éditeur,
// publication sur TikTok (si ouverte à ce compte), description TikTok écrite par Claude, potentiel et ses points forts, points à revoir du contrôle qualité,
// accroche.
import { useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { useSearchParams } from "next/navigation";
import { AlertTriangle, Check, Download, Pencil, VideoOff } from "lucide-react";
import CaptionBox from "@/components/app/clips/CaptionBox";
import EditorLink from "@/components/app/EditorLink";
import Potential from "@/components/app/Potential";
import TikTokPublish from "@/components/app/clips/TikTokPublish";
import StatusBadge from "@/components/app/StatusBadge";
import { Button } from "@/components/ui/button";
import type { Locale } from "@/i18n/routing";
import { BACKEND } from "@/lib/api";
import { formatDuration, type MeClip } from "@/lib/backoffice";

export default function ClipDetail({ clip }: { clip: MeClip }) {
  const t = useTranslations("clip");
  const ts = useTranslations("status");
  const tq = useTranslations("scoring");
  const locale = useLocale() as Locale;
  const src = clip.render_url ? `${BACKEND}${clip.render_url}` : null;
  // « Publier sur TikTok » depuis l'éditeur : fenêtre de publication ouverte à l'arrivée
  const publish = useSearchParams().get("publier") === "tiktok";
  // description TikTok : celle du clip, puis celle que Claude vient d'écrire (reprise par la fenêtre de publication)
  const [tiktokMeta, setTiktokMeta] = useState(clip.metadata.tiktok);
  return (
    <div className="grid grid-cols-1 gap-6 md:grid-cols-[minmax(0,16rem)_minmax(0,1fr)]">
      <div className="mx-auto flex w-full max-w-64 flex-col gap-3">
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
      <div className="flex min-w-0 flex-col gap-5">
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2 text-sm text-ink-muted">
            <StatusBadge status={clip.status} label={ts(clip.status)} />
            <span className="min-w-0 break-words">
              {[clip.video.title ?? t("video", { id: clip.video.id }), formatDuration(clip.duration)].filter(Boolean).join(" · ")}
            </span>
          </div>
          {!clip.expired && (
            <Button asChild className="self-start">
              {/* chargement complet (en-têtes COEP/COOP de l'éditeur), pas de navigation client */}
              <EditorLink clipId={clip.id} locale={locale}><Pencil aria-hidden="true" />{t("edit")}</EditorLink>
            </Button>
          )}
          {!clip.expired && (
            <TikTokPublish clipId={clip.id} src={src} ready={clip.status === "ready" || clip.status === "to_review"} durationS={clip.duration}
              meta={tiktokMeta} fallbackCaption={clip.title} autoOpen={publish} />
          )}
        </div>
        <CaptionBox clipId={clip.id} description={tiktokMeta?.description || null} left={clip.captions_left ?? 0}
          onGenerated={(m) => setTiktokMeta({ title: null, ...m })} />
        <section aria-labelledby="clip-potential" className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-4 text-sm">
          <h3 id="clip-potential" className="font-heading text-base font-semibold text-ink">{t("potential")}</h3>
          <div className="flex flex-col gap-1">
            <Potential value={clip.potential} badges={clip.badges} />
            {clip.kind && <p className="text-xs text-ink-faint">{tq(`kinds.${clip.kind}` as "kinds.podcast")}</p>}
          </div>
          <div>
            <p className="text-xs font-medium text-ink-faint">{t("qa")}</p>
            {clip.qa_score == null ? <p className="text-ink-muted">{t("qaNone")}</p>
              : clip.qa_issues.length === 0 ? (
                <p className="flex items-center gap-1.5 text-success-ink"><Check aria-hidden="true" className="size-4" />{tq("noIssue")}</p>
              ) : (
                <ul className="flex flex-col gap-1">
                  {clip.qa_issues.map((k) => (
                    <li key={k} className="flex items-start gap-1.5 text-warning-ink">
                      <AlertTriangle aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
                      <span><span className="sr-only">{tq("toReview")} : </span>
                        {tq.has(`issues.${k}` as "issues.cut_end") ? tq(`issues.${k}` as "issues.cut_end") : k}</span>
                    </li>
                  ))}
                </ul>
              )}
          </div>
          {clip.hook && (
            <div>
              <p className="text-xs font-medium text-ink-faint">{t("hook")}</p>
              <p className="break-words text-ink-muted">{clip.hook}</p>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
