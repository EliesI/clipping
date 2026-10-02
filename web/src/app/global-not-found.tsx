import type { Metadata } from "next";
import { inter, spaceGrotesk } from "@/lib/fonts";
import { THEME_SCRIPT } from "@/lib/theme";
import "./globals.css";

export const metadata: Metadata = { title: "404" };

// Adresse sans aucune route (experimental.globalNotFound) : rendu hors de toute mise en page, d'où le document
// complet. Aucune langue n'est connue à ce niveau, d'où un simple code 404 (les notFound() des pages passent par
// [locale]/not-found.tsx, traduite).
export default function GlobalNotFound() {
  return (
    <html lang="fr" className={`${inter.variable} ${spaceGrotesk.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body className="grid min-h-dvh place-items-center bg-canvas font-body text-ink">
        <h1 className="font-heading text-4xl font-bold">404</h1>
      </body>
    </html>
  );
}
