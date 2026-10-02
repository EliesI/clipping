"use client";
import { useTranslations } from "next-intl";
import type { Msg } from "@/lib/msg";

/** Traduit un message renvoyé par la logique de l'éditeur (clé complète « editor.… » et valeurs). */
export function useMsg(): (m: Msg) => string {
  // clé connue seulement à l'exécution : les fonctions de lib/ ne renvoient que des clés editor.* (testées)
  const t = useTranslations() as unknown as (key: string, values?: Msg["values"]) => string;
  return (m) => t(m.key, m.values);
}
