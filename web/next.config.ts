import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // l'éditeur appelle /backend/... ; Next.js relaie vers l'API FastAPI du réseau Docker (pas de CORS)
  async rewrites() {
    return [{ source: "/backend/:path*", destination: `${process.env.API_URL ?? "http://localhost:8000"}/:path*` }];
  },
  async headers() {
    // JASSUB utilise SharedArrayBuffer quand ces en-têtes sont présents (multi-thread)
    return [{ source: "/clips/:path*", headers: [
      { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
      { key: "Cross-Origin-Embedder-Policy", value: "require-corp" },
    ] }];
  },
};

export default nextConfig;
