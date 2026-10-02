// Raccourcis clavier de l'éditeur.
export type Shortcut = "play" | "prev" | "next" | "cut" | "undo" | "redo";

interface Key { key: string; ctrlKey: boolean; metaKey: boolean; shiftKey: boolean; altKey: boolean }

/**
 * Action d'une touche : Espace (lecture), ←/→ (image précédente / suivante), C (coupe), Ctrl+Z (annuler),
 * Ctrl+Y ou Ctrl+Maj+Z (rétablir). Rien quand le focus est dans un champ ; flèches laissées au défilement quand le
 * focus est dans une zone défilante au clavier (`inScrollRegion`) ; annuler / rétablir sont ignorés
 * pendant un glisser de la timeline (il fusionne ses mouvements dans l'entrée courante de l'historique).
 */
export function shortcutFor(ev: Key, ctx: { inField: boolean; dragging: boolean; inScrollRegion?: boolean }): Shortcut | null {
  if (ctx.inField || ev.altKey) return null;
  const key = ev.key.toLowerCase();
  if (ev.ctrlKey || ev.metaKey) {
    const s: Shortcut | null = key === "z" ? (ev.shiftKey ? "redo" : "undo") : key === "y" ? "redo" : null;
    return s && ctx.dragging ? null : s;
  }
  if (ev.shiftKey) return null;
  if (key === " ") return "play";
  // dans une zone défilante focalisée (timeline), les flèches la font défiler : pas d'image par image
  if (key === "arrowleft") return ctx.inScrollRegion ? null : "prev";
  if (key === "arrowright") return ctx.inScrollRegion ? null : "next";
  if (key === "c") return "cut";
  return null;
}

/** Cibles qui gardent leurs touches (Espace, flèches) : champs natifs et contrôles Radix rendus en boutons
 *  (listes, interrupteurs, onglets). Les raccourcis de l'éditeur y sont ignorés. */
const FIELD = "input, textarea, select, [contenteditable=true], [role=combobox], [role=switch], [role=listbox], " +
  "[role=option], [role=tab], [role=tablist]";

export function isFieldTarget(el: Element | null): boolean {
  return !!el?.closest(FIELD);
}

/** Zone défilante au clavier (attribut `data-arrow-scroll`, ex. la timeline) : les flèches y font défiler. */
export function isScrollRegionTarget(el: Element | null): boolean {
  return !!el?.closest("[data-arrow-scroll]");
}
