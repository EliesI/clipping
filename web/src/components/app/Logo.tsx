import { BRAND } from "@/config/brand";
import { cn } from "@/lib/utils";

/** Mot-logo : le nom de la marque (config/brand.ts) en Unbounded. `compact` : l'initiale seule (barre repliée,
 *  petits écrans), nom complet pour les lecteurs d'écran. Taille réglable par `className` (text-*). */
export default function Logo({ compact = false, className }: { compact?: boolean; className?: string }) {
  if (compact) {
    return (
      <span role="img" aria-label={BRAND.name}
        className={cn("inline-flex font-brand text-xl leading-none font-extrabold text-ink", className)}>
        {BRAND.name[0]}
      </span>
    );
  }
  return (
    <span className={cn("inline-flex font-brand text-xl leading-none font-extrabold tracking-tight text-ink", className)}>
      {BRAND.name}
    </span>
  );
}
