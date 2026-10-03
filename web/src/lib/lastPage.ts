// Page du backoffice visitée juste avant la page courante (sessionStorage, propre à l'onglet). Sert de « page
// concernée » au retour d'aide : `document.referrer` ne change pas lors d'une navigation client.
const PREVIOUS = "clipy:previous-page";
const CURRENT = "clipy:current-page";
const BACKOFFICE = /^\/(fr|en)\/app(?=[/?#]|$)/;

/** À appeler à chaque changement d'adresse (AppShell) : `path` = chemin complet, langue et query comprises. */
export function trackPage(path: string): void {
  try {
    const current = sessionStorage.getItem(CURRENT);
    if (current === path) return;
    if (current) sessionStorage.setItem(PREVIOUS, current);
    sessionStorage.setItem(CURRENT, path);
  } catch {
    // stockage indisponible (navigation privée, données bloquées) : pas de page précédente
  }
}

/** Page précédente du backoffice, ou null (inconnue, identique à `current` ou valeur inattendue). */
export function previousPage(current: string): string | null {
  try {
    const p = sessionStorage.getItem(PREVIOUS);
    return p && p !== current && BACKOFFICE.test(p) && !p.startsWith("//") ? p : null;
  } catch {
    return null;
  }
}
