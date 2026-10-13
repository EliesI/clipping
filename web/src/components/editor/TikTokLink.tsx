"use client";
// « Publier sur TikTok » dans l'en-tête de l'éditeur (si la fonction est ouverte à ce compte) : ouvre la fiche du clip
// avec sa fenêtre de publication (le rendu exporté est celui qui part).
import { useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Send } from "lucide-react";
import { Button } from "@/components/ui/button";
import { apiFetch, BACKEND } from "@/lib/api";
import type { AccountState } from "@/lib/tiktok";

export default function TikTokLink({ clipId, disabled }: { clipId: number; disabled: boolean }) {
  const t = useTranslations("tiktok");
  const locale = useLocale();
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    let live = true;
    apiFetch(`${BACKEND}/tiktok/account`).then(async (r) => {
      if (live && r.ok) setEnabled(((await r.json()) as AccountState).enabled);
    }).catch(() => {});
    return () => { live = false; };
  }, []);
  if (!enabled) return null;
  const label = <><Send aria-hidden="true" /><span className="max-sm:sr-only">{t("publish")}</span></>;
  return disabled ? (
    <Button type="button" variant="outline" size="sm" disabled aria-label={t("publish")}>{label}</Button>
  ) : (
    // navigation complète : l'éditeur a ses propres en-têtes (COEP/COOP)
    <Button asChild variant="outline" size="sm">
      <a href={`/${locale}/app/clips?clip=${clipId}&publier=tiktok`} aria-label={t("publish")}>{label}</a>
    </Button>
  );
}
