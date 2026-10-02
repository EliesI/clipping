import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ClipFactory",
  description: "Tes vidéos longues en clips verticaux prêts à poster",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="fr">
      <body>{children}</body>
    </html>
  );
}
