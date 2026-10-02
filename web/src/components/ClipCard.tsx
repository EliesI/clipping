import Link from "next/link";
import { BACKEND } from "@/lib/api";
import { type CardClip, STATUS_LABEL, formatDuration } from "@/lib/backoffice";

export default function ClipCard({ clip }: { clip: CardClip }) {
  const style = clip.has_render ? { backgroundImage: `url(${BACKEND}/clips/${clip.id}/thumb.jpg)` } : undefined;
  return (
    <Link href={`/app/clips/${clip.id}`} className="clip-card">
      <div className="clip-thumb" data-testid="thumb" style={style}>
        {clip.edited && <span className="badge">retouché</span>}
        <span className="clip-duration">{formatDuration(clip.duration)}</span>
      </div>
      <div className="clip-info">
        <span className="clip-title">{clip.title}</span>
        <span className={`clip-status status-${clip.status}`}>{STATUS_LABEL[clip.status]}</span>
      </div>
    </Link>
  );
}
