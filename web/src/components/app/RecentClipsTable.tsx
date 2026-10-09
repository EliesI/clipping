"use client";
import { ChevronRight, Film } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Link } from "@/i18n/navigation";
import { BACKEND } from "@/lib/api";
import { type CardClip, formatDuration, thumbUrl } from "@/lib/backoffice";
import DataTable, { type Column } from "./DataTable";
import StatusBadge from "./StatusBadge";

export interface RecentLabels {
  caption: string; clip: string; status: string; duration: string; edited: string; action: string;
  yes: string; no: string; open: string; noThumb: string;
  /** Libellé d'état par statut (status.*). */
  statuses: Record<CardClip["status"], string>;
  /** « Ouvrir le clip « {title} » » : nom accessible du bouton Ouvrir, un par ligne. */
  openClip: Record<number, string>;
}

/** Miniature 9:16 de 40 × 72 px (rendu du clip, sinon une icône). */
function Thumb({ clip, label }: { clip: CardClip; label: string }) {
  if (!clip.has_render) {
    return (
      <span role="img" aria-label={label} className="flex h-[72px] w-10 shrink-0 items-center justify-center rounded-sm bg-surface-raised text-ink-faint">
        <Film className="size-4" aria-hidden="true" />
      </span>
    );
  }
  return (
    <span data-testid="thumb" aria-hidden="true" className="relative h-[72px] w-10 shrink-0 overflow-hidden rounded-sm bg-surface-raised">
      {/* eslint-disable-next-line @next/next/no-img-element -- redirection signée vers le stockage */}
      <img src={thumbUrl(BACKEND, clip)} alt="" loading="lazy" decoding="async" className="absolute inset-0 size-full object-cover" />
    </span>
  );
}

/** « Derniers clips » du tableau de bord (esprit dashboard-01) : tableau ≥ 768 px, cartes compactes en dessous. */
export default function RecentClipsTable({ clips, labels }: { clips: CardClip[]; labels: RecentLabels }) {
  const columns: Column<CardClip>[] = [
    {
      key: "clip", header: labels.clip, sortValue: (c) => c.title,
      cell: (c) => (
        <span className="flex min-w-0 items-center gap-3">
          <Thumb clip={c} label={labels.noThumb} />
          <span className="line-clamp-2 max-w-[28rem] min-w-0 font-medium wrap-anywhere text-ink" title={c.title}>{c.title}</span>
        </span>
      ),
    },
    { key: "status", header: labels.status, sortValue: (c) => labels.statuses[c.status],
      cell: (c) => <StatusBadge status={c.status} label={labels.statuses[c.status]} /> },
    { key: "duration", header: labels.duration, sortValue: (c) => c.duration,
      cell: (c) => <span className="text-ink-muted tabular-nums">{formatDuration(c.duration)}</span> },
    { key: "edited", header: labels.edited, cell: (c) => <span className="text-ink-muted">{c.edited ? labels.yes : labels.no}</span> },
    {
      key: "action", header: labels.action,
      cell: (c) => (
        <Button asChild variant="outline" size="sm">
          <Link href={{ pathname: "/app/clips/[id]", params: { id: c.id } }} aria-label={labels.openClip[c.id]}>{labels.open}</Link>
        </Button>
      ),
    },
  ];
  return (
    <div className="md:rounded-lg md:border md:border-border md:bg-surface md:px-2">
      <DataTable columns={columns} rows={clips} rowKey={(c) => c.id} caption={labels.caption} renderCard={(c) => (
        // carte compacte : toute la carte mène au clip ; pas d'aria-label, le nom du lien est son contenu (titre, état,
        // durée, retouché)
        <Link href={{ pathname: "/app/clips/[id]", params: { id: c.id } }}
          className="flex min-w-0 items-center gap-3 rounded-lg border border-border bg-surface p-3 outline-none transition-colors hover:border-border-strong focus-visible:ring-2 focus-visible:ring-focus">
          <Thumb clip={c} label={labels.noThumb} />
          <span className="flex min-w-0 flex-1 flex-col items-start gap-1.5">
            <span className="line-clamp-2 text-sm font-medium wrap-anywhere text-ink" title={c.title}>{c.title}</span>
            <StatusBadge status={c.status} label={labels.statuses[c.status]} />
            <span className="text-xs text-ink-muted tabular-nums">
              {formatDuration(c.duration)}{c.edited && ` · ${labels.edited}`}
            </span>
          </span>
          <ChevronRight className="size-4 shrink-0 text-ink-faint" aria-hidden="true" />
        </Link>
      )} />
    </div>
  );
}
