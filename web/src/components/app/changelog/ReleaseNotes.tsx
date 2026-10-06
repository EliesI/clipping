// Contenu d'une version des notes de version : numéro, titre, date, liste des changements.
import type { Release } from "@/lib/changelog";

export default function ReleaseNotes({ release, dateLabel, headingLevel = 2 }: {
  release: Release; dateLabel: string; headingLevel?: 2 | 3;
}) {
  const H = headingLevel === 2 ? "h2" : "h3";
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="rounded-full bg-accent-soft px-2.5 py-0.5 font-mono text-xs font-semibold text-accent-ink">v{release.version}</span>
        <H className="font-heading text-lg font-semibold text-ink">{release.title}</H>
        <span className="text-sm text-ink-muted">{dateLabel}</span>
      </div>
      <ul className="flex list-disc flex-col gap-1.5 pl-5 text-sm text-ink-muted marker:text-accent">
        {release.items.map((item, i) => <li key={i}>{item}</li>)}
      </ul>
    </div>
  );
}
