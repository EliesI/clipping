import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";

const withNextIntl = createNextIntlPlugin("./src/i18n/request.ts");

const nextConfig: NextConfig = {
  output: "standalone",   // image de production (docker/web.prod.Dockerfile) ; sans effet sur `next dev`
  // l'éditeur s'ouvre aussi par http://127.0.0.1:3010 (et « web » pour le test de bout en bout, dans le réseau
  // Docker) : sans cela, le serveur de dev bloque ses ressources
  allowedDevOrigins: ["127.0.0.1", "web"],
  // l'éditeur appelle /backend/... ; Next.js relaie vers l'API FastAPI du réseau Docker (pas de CORS)
  experimental: {
    // le relais /backend met le corps des requêtes en mémoire et le tronque au-delà de cette taille (10 Mo par
    // défaut) : l'API attendrait alors la suite jusqu'au délai du relais. Au-dessus des 200 Mo permis au B-roll.
    proxyClientMaxBodySize: "210mb",
    // délai du relais (30 s par défaut) : laisse le temps d'écrire et de vérifier un gros fichier importé
    proxyTimeout: 120_000,
    // 404 des adresses sans route : la mise en page racine est un passe-plat ([locale] rend <html>), voir global-not-found.tsx
    globalNotFound: true,
  },
  async rewrites() {
    return [{ source: "/backend/:path*", destination: `${process.env.API_URL ?? "http://localhost:8000"}/:path*` }];
  },
  async headers() {
    // JASSUB utilise SharedArrayBuffer quand ces en-têtes sont présents (multi-thread)
    return [{ source: "/:locale/app/clips/:id/edit", headers: [
      { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
      { key: "Cross-Origin-Embedder-Policy", value: "require-corp" },
    ] }, {
      // le worker de JASSUB (empaqueté par Turbopack sous /_next/) doit déclarer la même politique, sinon
      // le navigateur refuse de le charger (ERR_BLOCKED_BY_RESPONSE)
      source: "/_next/:path*", headers: [{ key: "Cross-Origin-Embedder-Policy", value: "require-corp" }],
    }];
  },
};

export default withNextIntl(nextConfig);
