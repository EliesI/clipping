import type { ComponentProps } from "react";
import { Link } from "@/i18n/navigation";
import { BACKEND } from "@/lib/api";
import { type CardClip, formatDuration } from "@/lib/backoffice";
import { Badge } from "@/components/ui/badge";
import StatusBadge from "./StatusBadge";

export default function ClipCard({ clip, href, labels, at, onOpen }: {
  clip: CardClip; href: ComponentProps<typeof Link>["href"];
  labels: { edited: string; status: string; potential?: string };   // potential : « Potentiel 87/100 » (lecteur d'écran)
  at?: string;   // minutage du moment dans la vidéo d'origine (« 0:53:31 »)
  onOpen?: () => void;   // clic simple : ouvre le détail en fenêtre (le lien reste pour un nouvel onglet)
}) {
  const style = clip.has_render ? { backgroundImage: `url(${BACKEND}/clips/${clip.id}/thumb.jpg)` } : undefined;
  return (
    <Link href={href} onClick={(e) => {
      if (!onOpen || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      onOpen();
    }} className="group flex flex-col overflow-hidden rounded-lg border border-border bg-surface outline-none transition-colors hover:border-border-strong focus-visible:ring-2 focus-visible:ring-focus">
      <div className="relative aspect-[9/16] w-full bg-surface-raised bg-cover bg-center" data-testid="thumb" style={style}>
        {clip.edited && <Badge variant="secondary" className="absolute top-2 left-2">{labels.edited}</Badge>}
        {clip.potential != null && (
          <span aria-label={labels.potential} title={labels.potential}
            className="absolute top-2 right-2 rounded-sm bg-scrim px-1.5 py-0.5 text-xs font-bold tabular-nums text-white">
            {clip.potential}
          </span>
        )}
        <span className="absolute right-2 bottom-2 rounded-sm bg-scrim px-1.5 py-0.5 text-xs font-medium text-white">
          {formatDuration(clip.duration)}
        </span>
      </div>
      <div className="flex flex-col items-start gap-2 p-3">
        <span className="line-clamp-2 w-full text-sm font-medium break-words text-ink">{clip.title}</span>
        <div className="flex w-full flex-wrap items-center justify-between gap-1">
          <StatusBadge status={clip.status} label={labels.status} />
          {at && <span className="text-xs tabular-nums text-ink-muted">{at}</span>}
        </div>
      </div>
    </Link>
  );
}
