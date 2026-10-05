export type TokenName =
  | "canvas" | "surface" | "surface-raised"
  | "ink" | "ink-muted" | "ink-faint"
  | "border" | "border-strong"
  | "accent" | "accent-hover" | "accent-ink" | "accent-soft" | "focus"
  | "danger-solid" | "scrim"
  | "success" | "success-ink" | "warning" | "warning-ink"
  | "danger" | "danger-ink" | "info" | "info-ink"
  | "hero" | "hero-ink" | "hero-muted" | "hero-accent" | "hero-accent-end" | "brand-indigo" | "brand-fuchsia"
  | "night" | "night-ink" | "night-accent"
  | SidebarToken;

/** Variables du composant `sidebar` de shadcn, alias de nos tokens (même valeur dans les deux thèmes). */
export type SidebarToken =
  | "sidebar" | "sidebar-foreground" | "sidebar-accent" | "sidebar-accent-foreground"
  | "sidebar-primary" | "sidebar-primary-foreground" | "sidebar-border" | "sidebar-ring";

type BaseToken = Exclude<TokenName, SidebarToken>;

function withSidebar(t: Record<BaseToken, string>): Record<TokenName, string> {
  return {
    ...t,
    sidebar: t.surface, "sidebar-foreground": t.ink, "sidebar-accent": t["surface-raised"],
    "sidebar-accent-foreground": t.ink, "sidebar-primary": t.accent, "sidebar-primary-foreground": "#FFFFFF",
    "sidebar-border": t.border, "sidebar-ring": t.focus,
  };
}

/** Valeurs de l'identité (spec §3.1). Doit rester identique à `globals.css` (vérifié par `tokens-css.test.ts`) ; les contrastes sont vérifiés par `contrast.test.ts`. */
export const TOKENS: Record<"light" | "dark", Record<TokenName, string>> = {
  light: withSidebar({
    canvas: "#FAFAFC", surface: "#FFFFFF", "surface-raised": "#F3F2F8",
    ink: "#14121F", "ink-muted": "#4B4860", "ink-faint": "#625E78",
    border: "#E2E0EC", "border-strong": "#8D89A5",
    accent: "#7C3AED", "accent-hover": "#6D28D9", "accent-ink": "#6D28D9", "accent-soft": "#EDE9FE", focus: "#7C3AED",
    "danger-solid": "#991B1B", scrim: "rgba(0,0,0,0.6)",
    success: "#DCFCE7", "success-ink": "#166534", warning: "#FEF3C7", "warning-ink": "#92400E",
    danger: "#FEE2E2", "danger-ink": "#991B1B", info: "#DBEAFE", "info-ink": "#1E40AF",
    hero: "#FBFAFF", "hero-ink": "#14121F", "hero-muted": "#3D3A52", "hero-accent": "#5B21B6", "hero-accent-end": "#86198F",
    "brand-indigo": "#4F46E5", "brand-fuchsia": "#C026D3",
    night: "#08060F", "night-ink": "#F4F3FA", "night-accent": "#C4B5FD",
  }),
  dark: withSidebar({
    canvas: "#0B0B10", surface: "#13131A", "surface-raised": "#1B1B24",
    ink: "#F4F3FA", "ink-muted": "#B4B1C6", "ink-faint": "#9592A8",
    border: "rgba(255,255,255,0.08)", "border-strong": "#6E6A85",
    accent: "#7C3AED", "accent-hover": "#8754F4", "accent-ink": "#A78BFA", "accent-soft": "#2A1F47", focus: "#A78BFA",
    "danger-solid": "#991B1B", scrim: "rgba(0,0,0,0.6)",
    success: "#0F2E1B", "success-ink": "#4ADE80", warning: "#33260A", "warning-ink": "#FBBF24",
    danger: "#3A1414", "danger-ink": "#F87171", info: "#0F1F3D", "info-ink": "#60A5FA",
    hero: "#08060F", "hero-ink": "#F4F3FA", "hero-muted": "#DEDAEE", "hero-accent": "#C4B5FD", "hero-accent-end": "#F0ABFC",
    "brand-indigo": "#4F46E5", "brand-fuchsia": "#C026D3",
    night: "#08060F", "night-ink": "#F4F3FA", "night-accent": "#C4B5FD",
  }),
};

export const CONTRAST_PAIRS: { fg: TokenName | "white"; bg: TokenName; min: 4.5 | 3; label: string; under?: string }[] = [
  ...(["ink", "ink-muted", "ink-faint"] as const).flatMap((fg) =>
    (["canvas", "surface", "surface-raised"] as const).map((bg) => ({ fg, bg, min: 4.5 as const, label: `${fg} sur ${bg}` })),
  ),
  ...(["canvas", "surface", "surface-raised", "accent-soft"] as const).map((bg) => ({ fg: "accent-ink" as const, bg, min: 4.5 as const, label: `accent-ink sur ${bg}` })),
  { fg: "white", bg: "accent", min: 4.5, label: "blanc sur accent" },
  { fg: "white", bg: "accent-hover", min: 4.5, label: "blanc sur accent-hover" },
  { fg: "white", bg: "danger-solid", min: 4.5, label: "blanc sur danger-solid" },
  { fg: "success-ink", bg: "success", min: 4.5, label: "success-ink sur success" },
  { fg: "warning-ink", bg: "warning", min: 4.5, label: "warning-ink sur warning" },
  { fg: "danger-ink", bg: "danger", min: 4.5, label: "danger-ink sur danger" },
  { fg: "info-ink", bg: "info", min: 4.5, label: "info-ink sur info" },
  { fg: "canvas", bg: "ink", min: 4.5, label: "canvas sur ink (infobulle)" },
  // barre latérale : texte et groupes, entrée active / survol, entrées « bientôt », pastille de marque
  { fg: "sidebar-foreground", bg: "sidebar", min: 4.5, label: "sidebar-foreground sur sidebar" },
  { fg: "ink-faint", bg: "sidebar", min: 4.5, label: "ink-faint sur sidebar (groupes, « bientôt »)" },
  { fg: "ink-muted", bg: "sidebar", min: 4.5, label: "ink-muted sur sidebar (entrées)" },
  { fg: "sidebar-accent-foreground", bg: "sidebar-accent", min: 4.5, label: "sidebar-accent-foreground sur sidebar-accent (entrée active)" },
  { fg: "ink-muted", bg: "sidebar-accent", min: 4.5, label: "ink-muted sur sidebar-accent (badge « Bientôt »)" },
  { fg: "sidebar-primary-foreground", bg: "sidebar-primary", min: 4.5, label: "sidebar-primary-foreground sur sidebar-primary" },
  { fg: "sidebar-ring", bg: "sidebar", min: 3, label: "sidebar-ring sur sidebar" },
  // pastille sur une vidéo claire : le voile est composé sur du blanc
  { fg: "white", bg: "scrim", min: 4.5, label: "blanc sur scrim (fond clair)", under: "#FFFFFF" },
  ...(["canvas", "surface", "surface-raised"] as const).map((bg) => ({ fg: "border-strong" as const, bg, min: 3 as const, label: `border-strong sur ${bg}` })),
  ...(["canvas", "surface", "surface-raised"] as const).map((bg) => ({ fg: "focus" as const, bg, min: 3 as const, label: `focus sur ${bg}` })),
];
