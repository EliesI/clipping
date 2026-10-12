"use client";
// Menu « Logo » (et « Changer l'image ») : une image déjà importée pour ce clip, ou une image à importer (PNG, JPEG,
// WebP ; même import que le B-roll).
import { useRef, useState, type ChangeEvent, type ReactNode } from "react";
import { ImageUp } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { uploadAsset } from "@/lib/api";
import { apiErrorMsg, isImageAsset } from "@/lib/panels";
import { useMsg } from "./useMsg";

interface Props {
  clipId: number; assets: string[];
  /** Fichier importé : ajouté à la liste des fichiers du clip. */
  onAsset: (name: string) => void;
  /** Image choisie (déjà importée ou qui vient de l'être). */
  onPick: (asset: string) => void;
  trigger: ReactNode;
  /** Image actuelle (cochée dans la liste). */
  current?: string | null;
}

export default function LogoMenu({ clipId, assets, onAsset, onPick, trigger, current }: Props) {
  const t = useTranslations("editor.logo");
  const tm = useMsg();
  const file = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const images = assets.filter(isImageAsset);

  const upload = async (ev: ChangeEvent<HTMLInputElement>) => {
    const f = ev.target.files?.[0];
    ev.target.value = "";   // le même fichier pourra être choisi de nouveau
    if (!f) return;
    setBusy(f.name);
    try {
      const r = await uploadAsset(clipId, f);
      onAsset(r.name);
      if (r.kind !== "image") toast.error(t("notImage", { name: r.name }));
      else onPick(r.name);
    } catch (e) {
      toast.error(tm(apiErrorMsg(e)));
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <DropdownMenu modal={false}>
        <DropdownMenuTrigger asChild>{trigger}</DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="ed-layout-menu">
          <DropdownMenuLabel>{t("imported")}</DropdownMenuLabel>
          {images.length === 0 && <p className="ed-layout-note">{t("none")}</p>}
          {images.map((a) => (
            <DropdownMenuItem key={a} onSelect={() => onPick(a)} data-current={a === current || undefined}>
              <span className="truncate" title={a}>{a}</span>
            </DropdownMenuItem>
          ))}
          <DropdownMenuSeparator />
          <DropdownMenuItem disabled={!!busy} onSelect={() => file.current?.click()}>
            <ImageUp aria-hidden="true" />{busy ? t("importing", { name: busy }) : t("import")}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <input ref={file} type="file" className="sr-only" tabIndex={-1} aria-label={t("import")}
             accept="image/png,image/jpeg,image/webp" onChange={(e) => { void upload(e); }} />
    </>
  );
}
