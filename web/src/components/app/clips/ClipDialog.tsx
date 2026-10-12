"use client";
// Fenêtre d'un clip dans « Mes clips » : charge le détail du clip (API du compte) et l'affiche par-dessus la liste.
import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { Loader2 } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { apiFetch, BACKEND } from "@/lib/api";
import type { MeClip } from "@/lib/backoffice";
import ClipDetail from "./ClipDetail";

type Loaded = { id: number; clip: MeClip | null };   // clip null : introuvable ou d'un autre compte

export default function ClipDialog({ clipId, onClose }: { clipId: number | null; onClose: () => void }) {
  const t = useTranslations("clip");
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  useEffect(() => {
    if (clipId === null) return;
    let live = true;
    apiFetch(`${BACKEND}/me/clips/${clipId}`)
      .then(async (r) => (r.ok ? (await r.json()) as MeClip : null))
      .catch(() => null)
      .then((clip) => { if (live) setLoaded({ id: clipId, clip }); });
    return () => { live = false; };
  }, [clipId]);
  const current = loaded?.id === clipId ? loaded : null;     // détail d'un autre clip : encore en chargement
  return (
    <Dialog open={clipId !== null} onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent closeLabel={t("close")} className="max-h-[92dvh] overflow-y-auto sm:max-w-3xl">
        <DialogHeader className="min-w-0">
          {/* mot très long (titre sans espace) : coupé n'importe où plutôt que d'élargir la fenêtre */}
          <DialogTitle className="pr-8 [overflow-wrap:anywhere]">{current?.clip?.title ?? t("loading")}</DialogTitle>
          <DialogDescription className="sr-only">{t("dialogHint")}</DialogDescription>
        </DialogHeader>
        {!current ? (
          <p className="flex items-center gap-2 text-sm text-ink-muted"><Loader2 aria-hidden="true" className="size-4 animate-spin" />{t("loading")}</p>
        ) : current.clip ? <ClipDetail clip={current.clip} />
          : <p role="alert" className="text-sm text-danger-ink">{t("notFound")}</p>}
      </DialogContent>
    </Dialog>
  );
}
