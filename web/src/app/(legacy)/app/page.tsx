import ClipCard from "@/components/app/ClipCard";
import { apiGet, requireUser } from "@/lib/session";
import { type MeVideo, STATUS_LABEL, formatDuration } from "@/lib/backoffice";

export default async function MyClips() {
  await requireUser("/fr/app", "fr");
  const { data } = await apiGet<MeVideo[]>("/me/videos");
  const videos = data ?? [];
  if (!videos.length) return <div className="bo-empty"><p>Aucun clip pour l&apos;instant — l&apos;import arrive bientôt.</p></div>;
  return (
    <>
      <h1>Mes clips</h1>
      {videos.map((v) => (
        <section key={v.id} className="bo-video">
          <header>
            <h2>{v.title ?? `Vidéo ${v.id}`}</h2>
            <p>{[v.channel, formatDuration(v.duration_s), `${v.clips.length} clip${v.clips.length > 1 ? "s" : ""}`]
                .filter(Boolean).join(" · ")}</p>
          </header>
          <div className="clip-grid">{v.clips.map((c) => <ClipCard key={c.id} clip={c} href={{ pathname: "/app/clips/[id]", params: { id: c.id } }} labels={{ edited: "retouché", status: STATUS_LABEL[c.status] }} />)}</div>
        </section>
      ))}
    </>
  );
}
