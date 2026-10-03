export type ThemeChoice = "light" | "dark" | "system";
export const THEME_COOKIE = "theme";

function systemDark(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: dark)").matches;
}

export function applyTheme(choice: ThemeChoice): void {
  document.cookie = `${THEME_COOKIE}=${choice}; path=/; max-age=31536000; samesite=lax`;
  const dark = choice === "dark" || (choice === "system" && systemDark());
  document.documentElement.classList.toggle("dark", dark);
}

/** Choix lu dans une chaîne de cookies (document.cookie) ; inconnu ou absent : « system ». */
export function themeFromCookie(cookie: string | undefined): ThemeChoice {
  const m = cookie?.match(/(?:^|; )theme=(light|dark|system)(?:;|$)/);
  return (m?.[1] as ThemeChoice | undefined) ?? "system";
}

/** Repose la classe `dark` d'après le cookie (sans le réécrire) : après un rendu qui a remplacé les attributs de <html>. */
export function syncTheme(): void {
  const choice = themeFromCookie(document.cookie);
  document.documentElement.classList.toggle("dark", choice === "dark" || (choice === "system" && systemDark()));
}

/** Exécuté dans le <head> avant le rendu : pas de flash de thème. */
export const THEME_SCRIPT = `(function(){try{var m=document.cookie.match(/(?:^|; )theme=(light|dark|system)/);var c=m?m[1]:"system";var d=c==="dark"||(c==="system"&&window.matchMedia("(prefers-color-scheme: dark)").matches);document.documentElement.classList.toggle("dark",d);}catch(e){}})();`;
