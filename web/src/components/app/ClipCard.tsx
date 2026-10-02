import type { ComponentProps } from "react";
import { Link } from "@/i18n/navigation";
import { BACKEND } from "@/lib/api";
import { type CardClip, formatDuration } from "@/lib/backoffice";
import { Badge } from "@/components/ui/badge";
import StatusBadge from "./StatusBadge";

export default function ClipCard({ clip, href, labels }: {
  clip: CardClip; href: ComponentProps<typeof Link>["href"]; labels: { edited: string; status: string };
}) {
  const style = clip.has_render ? { backgroundImage: `url(${BACKEND}/clips/${clip.id}/thumb.jpg)` } : undefined;
  return (
    <Link href={href} className="group flex flex-col overflow-hidden rounded-lg border border-border bg-surface outline-none transition-colors hover:border-border-strong focus-visible:ring-2 focus-visible:ring-focus">
      <div className="relative aspect-[9/16] w-full bg-surface-raised bg-cover bg-center" data-testid="thumb" style={style}>
        {clip.edited && <Badge variant="secondary" className="absolute top-2 left-2">{labels.edited}</Badge>}
        <span className="absolute right-2 bottom-2 rounded-sm bg-scrim px-1.5 py-0.5 text-xs font-medium text-white">
          {formatDuration(clip.duration)}
        </span>
      </div>
      <div className="flex flex-col items-start gap-2 p-3">
        <span className="line-clamp-2 w-full text-sm font-medium break-words text-ink">{clip.title}</span>
        <StatusBadge status={clip.status} label={labels.status} />
      </div>
    </Link>
  );
}
