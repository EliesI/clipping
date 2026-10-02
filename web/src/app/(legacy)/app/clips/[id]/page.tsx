import Link from "next/link";
import { notFound } from "next/navigation";
import CopyButton from "@/components/app/CopyButton";
import { BACKEND } from "@/lib/api";
import { apiGet, requireUser } from "@/lib/session";
import { type MeClip, PLATFORM_LABEL, STATUS_LABEL, formatDuration } from "@/lib/backoffice";

// Textes FR en attendant l'i18n (tâche 4)
const COPY_LABELS = { copy: "Copier", copied: "Copié", failed: "Échec" };

export default async function ClipPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^\d+$/.test(id)) notFound();
  await requireUser(`/fr/app/clips/${id}`, "fr");
  const { status, data: clip } = await apiGet<MeClip>(`/me/clips/${id}`);
  if (status === 404 || !clip) notFound();
  const src = clip.render_url ? `${BACKEND}${clip.render_url}` : null;
  return (
    <>
      <p className="bo-back"><Link href="/app">← Mes clips</Link></p>
      <div className="clip-detail">
        <div className="clip-player">
          {src ? (
            <>
              <video src={src} controls playsInline preload="metadata" />
              <a className="btn" href={src} download>Télécharger le MP4</a>
            </>
          ) : <div className="no-render">Pas encore de rendu</div>}
        </div>
        <div className="clip-side">
          <h1>{clip.title}</h1>
          <p className="muted">{[clip.video.title, formatDuration(clip.duration), STATUS_LABEL[clip.status]]
              .filter(Boolean).join(" · ")}</p>
          <Link className="btn primary" href={`/clips/${clip.id}/edit`}>Modifier dans l&apos;éditeur</Link>
          {Object.entries(clip.metadata).map(([platform, m]) => (
            <section key={platform} className="meta">
              <h2>{PLATFORM_LABEL[platform] ?? platform}</h2>
              {m.title && <div className="meta-row"><p>{m.title}</p><CopyButton text={m.title} labels={COPY_LABELS} /></div>}
              <div className="meta-row"><p>{m.description}</p><CopyButton text={m.description} labels={COPY_LABELS} /></div>
              {m.hashtags.length > 0 && (
                <div className="meta-row"><p>{m.hashtags.join(" ")}</p><CopyButton text={m.hashtags.join(" ")} labels={COPY_LABELS} /></div>
              )}
            </section>
          ))}
          <section className="meta">
            <h2>Contrôle qualité</h2>
            <p>{clip.qa_score != null ? `Note : ${clip.qa_score.toFixed(1)} / 10` : "Pas encore noté"}</p>
            {clip.hook && <p className="muted">Accroche : {clip.hook}</p>}
          </section>
        </div>
      </div>
    </>
  );
}
