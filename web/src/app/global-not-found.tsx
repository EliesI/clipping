import type { Metadata } from "next";
import Logo from "@/components/app/Logo";
import { BRAND } from "@/config/brand";
import { FONT_VARIABLES } from "@/lib/fonts";
import { THEME_SCRIPT } from "@/lib/theme";
import "./globals.css";

export const metadata: Metadata = { title: `404 · ${BRAND.name}` };

// Adresse sans aucune route (experimental.globalNotFound) : rendu hors de toute mise en page, d'où le document
// complet. Aucune langue n'est connue à ce niveau, d'où un simple code 404 (les notFound() des pages passent par
// [locale]/not-found.tsx, traduite).
export default function GlobalNotFound() {
  return (
    <html lang="fr" className={FONT_VARIABLES} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body className="grid min-h-dvh place-content-center justify-items-center gap-6 bg-canvas font-body text-ink">
        <Logo className="text-2xl" />
        <h1 className="font-heading text-4xl font-bold">404</h1>
      </body>
    </html>
  );
}
