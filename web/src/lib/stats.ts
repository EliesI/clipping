// Statistiques de visite : Umami sur le VPS (compose.prod.yaml), script et envoi par /stats (deploy/Caddyfile), en prod.

/** Identifiant du site dans Umami (créé avec cet identifiant à l'installation, scripts/umami-setup.sh). */
export const STATS_ID = "6a8e9771-8593-4c5e-81be-20675d552947";

/** Pages de l'app (comptes connectés) : non envoyées. */
export const APP_PATH = /^\/((fr|en)\/)?app(\/|$)/;

/** Filtre `data-before-send` du script d'Umami : renvoie false pour ne pas envoyer. */
export const STATS_FILTER = `window.clipyStats=function(t,p){return p&&p.url&&${APP_PATH}.test(p.url.split("?")[0])?false:p}`;
