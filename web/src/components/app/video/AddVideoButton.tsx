"use client";
import { useState } from "react";
import { useTranslations } from "next-intl";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import AddVideoDialog from "./AddVideoDialog";

/** Bouton « Ajouter une vidéo » et sa fenêtre ; `defaultOpen` : ouverte d'emblée (Mes clips?ajouter=1). */
export default function AddVideoButton({ defaultOpen = false }: { defaultOpen?: boolean }) {
  const t = useTranslations("addVideo");
  const [open, setOpen] = useState(defaultOpen);
  return (
    <>
      <Button onClick={() => setOpen(true)}><Plus aria-hidden="true" />{t("open")}</Button>
      <AddVideoDialog open={open} onOpenChange={setOpen} />
    </>
  );
}
