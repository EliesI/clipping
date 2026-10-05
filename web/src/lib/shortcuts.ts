// Raccourcis clavier de l'éditeur.
export type Shortcut = "play" | "prev" | "next" | "cut" | "undo" | "redo" | "delete" | "reframe"
  | "rewind" | "pause" | "faster" | "markIn" | "markOut" | "marker" | "prevEdit" | "nextEdit" | "back1s" | "fwd1s";

interface Key { key: string; ctrlKey: boolean; metaKey: boolean; shiftKey: boolean; altKey: boolean }

/**
 * Action d'une touche : Espace (lecture), ←/→ (image précédente / suivante), Maj+←/→ (une seconde), ↑/↓ (point de
 * montage précédent / suivant), J/K/L (reculer, pause, lecture plus rapide), I/O (points In / Out), M (repère),
 * C (coupe), X (recadrer), Ctrl+Z (annuler),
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
  if (ev.shiftKey) {
    if (key === "arrowleft") return ctx.inScrollRegion ? null : "back1s";
    if (key === "arrowright") return ctx.inScrollRegion ? null : "fwd1s";
    return null;
  }
  if (key === " ") return "play";
  if (key === "arrowup") return "prevEdit";
  if (key === "arrowdown") return "nextEdit";
  if (key === "j") return "rewind";
  if (key === "k") return "pause";
  if (key === "l") return "faster";
  if (key === "i") return ctx.dragging ? null : "markIn";
  if (key === "o") return ctx.dragging ? null : "markOut";
  if (key === "m") return "marker";
  // dans une zone défilante focalisée (timeline), les flèches la font défiler : pas d'image par image
  if (key === "arrowleft") return ctx.inScrollRegion ? null : "prev";
  if (key === "arrowright") return ctx.inScrollRegion ? null : "next";
  if (key === "c") return "cut";
  if (key === "x") return ctx.dragging ? null : "reframe";
  if (key === "delete" || key === "backspace") return ctx.dragging ? null : "delete";
  return null;
}

/** Cibles qui gardent leurs touches (Espace, flèches) : champs natifs et contrôles Radix rendus en boutons
 *  (listes, interrupteurs, onglets). Les raccourcis de l'éditeur y sont ignorés. */
const FIELD = "input, textarea, select, [contenteditable=true], [role=combobox], [role=switch], [role=listbox], " +
  "[role=option], [role=tab], [role=tablist]";

export function isFieldTarget(el: Element | null): boolean {
  // une fenêtre ouverte (zone de la webcam…) garde ses touches : rien n'atteint l'éditeur derrière elle
  return !!el?.closest(FIELD) || !!el?.closest("[role=dialog]");
}

/** Zone défilante au clavier (attribut `data-arrow-scroll`, ex. la timeline) : les flèches y font défiler, sauf si
 *  elle a reçu le focus par un clic (`data-focus-origin="pointer"`) : après un clic dans la timeline, ←/→ avancent
 *  d'une image ; après Tab, elles la font défiler. */
export function isScrollRegionTarget(el: Element | null): boolean {
  return !!el?.closest('[data-arrow-scroll]:not([data-focus-origin="pointer"])');
}

type FocusEv = { target: EventTarget | null; currentTarget: EventTarget | null };
const zone = (ev: FocusEv) => (ev.currentTarget instanceof HTMLElement ? ev.currentTarget : null);

/** Écouteurs à poser sur la zone défilante : retiennent si son focus vient d'un pointeur (clic, toucher) ou du
 *  clavier. `:focus-visible` ne suffit pas : Chromium peut le basculer à la première touche pressée. */
export const focusOriginListeners = {
  pointerdown: (ev: FocusEv) => { const el = zone(ev); if (el) el.dataset.focusOrigin = "pointer"; },
  focus: (ev: FocusEv) => {
    const el = zone(ev);
    if (el && ev.target === el && el.dataset.focusOrigin !== "pointer") el.dataset.focusOrigin = "keyboard";
  },
  blur: (ev: FocusEv) => { const el = zone(ev); if (el && ev.target === el) delete el.dataset.focusOrigin; },
};
