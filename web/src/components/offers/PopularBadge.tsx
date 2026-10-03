import { Badge } from "@/components/ui/badge";

/** Bandeau « Le plus populaire » posé sur le bord haut d'une carte (la carte doit être `relative`). */
export function PopularBadge({ label }: { label: string }) {
  return (
    <Badge className="absolute -top-3 left-1/2 z-10 -translate-x-1/2 px-3 py-1 text-xs font-semibold shadow-soft">
      {label}
    </Badge>
  );
}

/** Mise en avant d'une carte populaire : bordure et fond d'accent, un peu plus grande dès 1024 px. */
export const POPULAR_CARD = "border-accent bg-accent-soft ring-1 ring-accent shadow-soft lg:scale-[1.03]";
