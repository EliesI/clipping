// Raccourcis clavier de l'éditeur.
export type Shortcut = "play" | "prev" | "next" | "cut" | "undo" | "redo";

interface Key { key: string; ctrlKey: boolean; metaKey: boolean; shiftKey: boolean; altKey: boolean }

/**
 * Action d'une touche : Espace (lecture), ←/→ (image précédente / suivante), C (coupe), Ctrl+Z (annuler),
 * Ctrl+Y ou Ctrl+Maj+Z (rétablir). Rien quand le focus est dans un champ ; annuler / rétablir sont ignorés
 * pendant un glisser de la timeline (il fusionne ses mouvements dans l'entrée courante de l'historique).
 */
export function shortcutFor(ev: Key, ctx: { inField: boolean; dragging: boolean }): Shortcut | null {
  if (ctx.inField || ev.altKey) return null;
  const key = ev.key.toLowerCase();
  if (ev.ctrlKey || ev.metaKey) {
    const s: Shortcut | null = key === "z" ? (ev.shiftKey ? "redo" : "undo") : key === "y" ? "redo" : null;
    return s && ctx.dragging ? null : s;
  }
  if (ev.shiftKey) return null;
  if (key === " ") return "play";
  if (key === "arrowleft") return "prev";
  if (key === "arrowright") return "next";
  if (key === "c") return "cut";
  return null;
}
