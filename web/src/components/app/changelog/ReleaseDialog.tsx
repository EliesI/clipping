"use client";
// Fenêtre du tableau de bord : la dernière version des notes, tant que le compte ne l'a pas vue. La fermer (ou suivre
// le lien vers toutes les notes) la marque comme vue.
import { useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Link } from "@/i18n/navigation";
import { markSeen, type Release } from "@/lib/changelog";
import ReleaseNotes from "./ReleaseNotes";

export default function ReleaseDialog({ release }: { release: Release }) {
  const t = useTranslations("changelog");
  const format = useFormatter();
  const [open, setOpen] = useState(true);
  function close() {
    setOpen(false);
    void markSeen(release.version);
  }
  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) close(); }}>
      <DialogContent closeLabel={t("close")} className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("popupTitle")}</DialogTitle>
          <DialogDescription>{t("popupText")}</DialogDescription>
        </DialogHeader>
        <ReleaseNotes release={release} headingLevel={3}
          dateLabel={format.dateTime(new Date(release.date), { day: "numeric", month: "long", year: "numeric" })} />
        <DialogFooter className="flex-col-reverse gap-2 sm:flex-row">
          <Button asChild variant="outline"><Link href="/app/changelog" onClick={close}>{t("seeAll")}</Link></Button>
          <Button onClick={close}>{t("ok")}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
