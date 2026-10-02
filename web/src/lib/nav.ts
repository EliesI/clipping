/** Chemin de retour après connexion : seulement un chemin interne (« /… »). On refuse « // », tout antislash,
 *  espace ou caractère de contrôle (les navigateurs suppriment tabulations et sauts de ligne : « /\t/evil.com »
 *  deviendrait « //evil.com »), puis on vérifie que l'URL résolue reste sur la même origine. */
export function safeNext(s: string | null | undefined): string {
  if (!s || !s.startsWith("/") || s.startsWith("//") || /[\x00-\x20\x7f\\]/.test(s)) return "/app";
  try {
    const u = new URL(s, "http://x");
    return u.origin === "http://x" && u.pathname.startsWith("/") ? s : "/app";
  } catch {
    return "/app";
  }
}

export function loginUrl(path: string): string {
  return `/connexion?suite=${encodeURIComponent(path)}`;
}
