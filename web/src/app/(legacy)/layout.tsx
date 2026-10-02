import type { Metadata } from "next";
import { NextIntlClientProvider } from "next-intl";
import messages from "../../../messages/fr.json";
import "../globals.css";

// PROVISOIRE (tâches 5 à 7) : mise en page des pages pas encore migrées sous [locale] (accueil, backoffice,
// éditeur), servies aussi sous /fr/... et /en/... par la réécriture de transition de proxy.ts. À supprimer avec elles.
export const metadata: Metadata = {
  title: "ClipFactory",
  description: "Tes vidéos longues en clips verticaux prêts à poster",
};

export default function LegacyLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr">
      <body>
        <NextIntlClientProvider locale="fr" messages={messages}>{children}</NextIntlClientProvider>
      </body>
    </html>
  );
}
