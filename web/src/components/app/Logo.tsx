import { cn } from "@/lib/utils";

/** Pictogramme : écran vertical 9:16 arrondi + éclair. */
function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 18 32" className={cn("h-8 w-[1.125rem] shrink-0", className)} aria-hidden="true" focusable="false">
      <rect x="1" y="1" width="16" height="30" rx="4.5" fill="none" stroke="currentColor" strokeWidth="2" />
      <path d="M10.5 6 4.5 18h4l-1 8 6-12h-4z" className="fill-accent" />
    </svg>
  );
}

export default function Logo({ name, compact = false }: { name: string; compact?: boolean }) {
  if (compact) {
    return (
      <span role="img" aria-label={name} className="inline-flex text-ink">
        <Mark />
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-2 text-ink">
      <Mark />
      <span className="font-heading text-lg font-bold">{name}</span>
    </span>
  );
}
