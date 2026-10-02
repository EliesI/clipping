/** Chemin de retour après connexion : seulement un chemin interne (« /… » mais ni « // » ni « /\ »). */
export function safeNext(s: string | null | undefined): string {
  return s && s.startsWith("/") && !s.startsWith("//") && !s.startsWith("/\\") ? s : "/app";
}

export function loginUrl(path: string): string {
  return `/connexion?suite=${encodeURIComponent(path)}`;
}
