import type { LegalHost } from "@/lib/session";

export interface LegalSection {
  id: string;
  title: string;
  paragraphs: string[];
  hosts?: (LegalHost & { role: string })[];
  phone?: { label: string; text: string; href: string };
}

/** Page légale : titre, version, sections (paragraphes séparés par une ligne vide dans les messages). */
export default function LegalDocument({ title, updated, sections }: {
  title: string; updated: string; sections: LegalSection[];
}) {
  return (
    <article className="flex flex-col gap-8">
      <header className="flex flex-col gap-2">
        <h1 className="font-heading text-2xl font-bold text-balance text-ink md:text-3xl">{title}</h1>
        <p className="text-sm text-ink-muted">{updated}</p>
      </header>
      {sections.map((s) => (
        <section key={s.id} aria-labelledby={`legal-${s.id}`} className="flex flex-col gap-3">
          <h2 id={`legal-${s.id}`} className="font-heading text-lg font-bold text-ink md:text-xl">{s.title}</h2>
          {s.paragraphs.map((p, i) => <p key={i} className="leading-relaxed break-words text-ink-muted">{p}</p>)}
          {s.phone && (
            <p className="leading-relaxed text-ink-muted">
              {s.phone.label}{" : "}
              <a href={s.phone.href} className="rounded-sm text-accent-ink underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-focus">{s.phone.text}</a>
            </p>
          )}
          {s.hosts && (
            <ul className="flex flex-col gap-3">
              {s.hosts.map((h) => (
                <li key={h.id} className="rounded-lg border border-border bg-surface p-4 text-sm break-words">
                  <p className="font-medium text-ink">{h.nom}</p>
                  <p className="text-ink-muted">{h.role}</p>
                  {h.adresse && <p className="text-ink-muted">{h.adresse}</p>}
                  <a href={h.site} rel="noopener noreferrer"
                    className="inline-flex min-h-10 items-center rounded-sm text-accent-ink underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-focus md:min-h-8">
                    {h.site.replace(/^https:\/\//, "")}
                  </a>
                </li>
              ))}
            </ul>
          )}
        </section>
      ))}
    </article>
  );
}
