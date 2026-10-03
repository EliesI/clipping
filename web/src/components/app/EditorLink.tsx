import type { ComponentProps } from "react";
import { getPathname } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";

/** Adresse localisée de l'éditeur d'un clip. */
export function editorHref(id: number | string, locale: Locale): string {
  return getPathname({ href: { pathname: "/app/clips/[id]/edit", params: { id: String(id) } }, locale });
}

/** Lien vers l'éditeur : balise <a> simple, donc chargement complet de la page (pas de navigation client) pour que
 *  le document reçoive les en-têtes COEP/COOP (isolation, SharedArrayBuffer pour JASSUB). À utiliser partout où
 *  l'on pointe vers …/edit, à la place de Link. */
export default function EditorLink({ clipId, locale, ...props }: ComponentProps<"a"> & { clipId: number | string; locale: Locale }) {
  return <a href={editorHref(clipId, locale)} {...props} />;
}
