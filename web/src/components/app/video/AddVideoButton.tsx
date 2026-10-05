"use client";
import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { usePathname, useRouter } from "@/i18n/navigation";
import AddVideoDialog from "./AddVideoDialog";

/** Bouton « Ajouter une vidéo » et sa fenêtre. `?ajouter=1` dans l'adresse l'ouvre (`&lien=` pré-remplit le lien), y compris quand on est déjà sur
 *  la page (entrée « Nouvelle vidéo » de la barre latérale) ; le paramètre est retiré à la fermeture. */
export default function AddVideoButton({ defaultOpen = false }: { defaultOpen?: boolean }) {
  const t = useTranslations("addVideo");
  const params = useSearchParams();
  const pathname = usePathname();
  const router = useRouter();
  const wanted = params.get("ajouter") === "1";
  const [open, setOpen] = useState(defaultOpen || wanted);
  useEffect(() => { if (wanted) setOpen(true); }, [wanted]);
  function change(next: boolean) {
    setOpen(next);
    if (!next && wanted) {
      const rest = new URLSearchParams(params.toString());
      rest.delete("ajouter");
      rest.delete("lien");
      router.replace({ pathname, query: Object.fromEntries(rest) } as never, { scroll: false });
    }
  }
  return (
    <>
      <Button onClick={() => setOpen(true)}><Plus aria-hidden="true" />{t("open")}</Button>
      <AddVideoDialog open={open} onOpenChange={change} initialUrl={params.get("lien") ?? ""} />
    </>
  );
}
