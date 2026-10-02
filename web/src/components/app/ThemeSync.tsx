"use client";
import { useLayoutEffect } from "react";
// usePathname de next/navigation (et non @/i18n/navigation) : chemin complet avec la langue, qui change donc aussi
// quand seule la langue change
import { usePathname } from "next/navigation";
import { syncTheme } from "@/lib/theme";

/** Changer de langue remonte la mise en page [locale] et React remplace les attributs de <html> : la classe `dark`
 *  posée par THEME_SCRIPT (thème « système ») disparaîtrait. On la repose après chaque navigation, avant l'affichage. */
export default function ThemeSync() {
  const path = usePathname();
  useLayoutEffect(() => { syncTheme(); }, [path]);
  return null;
}
