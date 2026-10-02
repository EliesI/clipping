import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Éditeur de montage",
  description: "Montage des clips verticaux",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="fr">
      <body>{children}</body>
    </html>
  );
}
