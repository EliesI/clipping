import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // l'éditeur s'ouvre aussi par http://127.0.0.1:3010 (et « web » pour le test de bout en bout, dans le réseau
  // Docker) : sans cela, le serveur de dev bloque ses ressources
  allowedDevOrigins: ["127.0.0.1", "web"],
  // l'éditeur appelle /backend/... ; Next.js relaie vers l'API FastAPI du réseau Docker (pas de CORS)
  async rewrites() {
    return [{ source: "/backend/:path*", destination: `${process.env.API_URL ?? "http://localhost:8000"}/:path*` }];
  },
  async headers() {
    // JASSUB utilise SharedArrayBuffer quand ces en-têtes sont présents (multi-thread)
    return [{ source: "/clips/:path*", headers: [
      { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
      { key: "Cross-Origin-Embedder-Policy", value: "require-corp" },
    ] }, {
      // le worker de JASSUB (empaqueté par Turbopack sous /_next/) doit déclarer la même politique, sinon
      // le navigateur refuse de le charger (ERR_BLOCKED_BY_RESPONSE)
      source: "/_next/:path*", headers: [{ key: "Cross-Origin-Embedder-Policy", value: "require-corp" }],
    }];
  },
};

export default nextConfig;
