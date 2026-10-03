import type { Locale } from "@/i18n/routing";
import { OG_SIZE, ogImage } from "@/lib/og";

export const size = OG_SIZE;
export const contentType = "image/png";
/** Texte alternatif commun aux deux langues (le fichier d'image ne peut pas le traduire). */
export const alt = "Clipy : clips verticaux sous-titrés / subtitled vertical clips";

export default async function Image({ params }: { params: Promise<{ locale: string }> }) {
  return ogImage((await params).locale as Locale);
}
