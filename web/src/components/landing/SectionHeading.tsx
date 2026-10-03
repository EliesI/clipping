import { cn } from "@/lib/utils";

/** En-tête de section : sur-titre discret en accent, titre, chapeau facultatif. */
export default function SectionHeading({ id, eyebrow, title, text, extra, className }: {
  id: string; eyebrow: string; title: string; text?: string; extra?: React.ReactNode; className?: string;
}) {
  return (
    <div className={cn("mx-auto max-w-2xl text-center", className)}>
      <p className="flex items-center justify-center gap-2 text-sm font-medium text-accent-ink">{eyebrow}{extra}</p>
      <h2 id={id} className="mt-2 font-heading text-3xl font-bold tracking-tight text-balance md:text-4xl">{title}</h2>
      {text && <p className="mt-4 text-base text-ink-muted md:text-lg">{text}</p>}
    </div>
  );
}
