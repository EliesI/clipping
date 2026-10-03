import type { Metadata } from "next";

/** Hors prod (CF_ENV ≠ prod, lu à l'exécution par le serveur du site) : pages non indexées. */
export function robotsFor(env: string | undefined): Metadata["robots"] {
  return env === "prod" ? undefined : { index: false, follow: false };
}
