"use client";
// Menu de mise en page posé sur l'aperçu (et ouvert par un clic droit sur la piste Cadrage) : s'applique aux segments
// sélectionnés dans la timeline, sinon à celui sous la tête de lecture ; donne aussi accès au recadrage.
import { Crop } from "lucide-react";
import { useTranslations } from "next-intl";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuShortcut,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { commonLayout, type Target } from "@/lib/reframe";
import type { Layout } from "@/lib/types";
import LayoutIcon from "./LayoutIcon";
import { LAYOUT_CHOICES } from "./ReframeDialog";

interface Props {
  targets: Target[];
  /** Mise en page webcam + jeu : les mises en page par segment ne s'appliquent pas, seul le recadrage reste. */
  camsplit: boolean;
  onLayout: (layout: Layout | null) => void;
  onReframe: () => void;
  /** Bouton du menu (sur l'aperçu), ou point d'ancrage invisible (clic droit). */
  trigger: React.ReactNode;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}

export default function LayoutMenu({ targets, camsplit, onLayout, onReframe, trigger, open, onOpenChange }: Props) {
  const t = useTranslations("editor.reframe");
  const tl = useTranslations("editor.inspector.layoutOptions");
  const current = commonLayout(targets);
  return (
    <DropdownMenu open={open} onOpenChange={onOpenChange} modal={false}>
      <DropdownMenuTrigger asChild>{trigger}</DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="ed-layout-menu">
        <DropdownMenuLabel>{targets.length > 1 ? t("forSegments", { n: targets.length }) : t("forSegment")}</DropdownMenuLabel>
        {camsplit ? <p className="ed-layout-note">{t("camsplitNote")}</p> : LAYOUT_CHOICES.map((l) => (
          <DropdownMenuItem key={l ?? "auto"} disabled={!targets.length} onSelect={() => onLayout(l)}
                            data-current={current === l || undefined}>
            <LayoutIcon layout={l ?? "auto"} className="ed-layout-icon" />{tl(l ?? "auto")}
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem disabled={targets.length !== 1} onSelect={onReframe}>
          <Crop aria-hidden="true" />{t("open")}<DropdownMenuShortcut>X</DropdownMenuShortcut>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Libellé court de la mise en page sous la tête de lecture, pour le bouton du menu. */
export function useLayoutLabel() {
  const tl = useTranslations("editor.inspector.layoutOptions");
  const t = useTranslations("editor.reframe");
  return (targets: Target[]) => {
    if (targets.length > 1) return t("forSegments", { n: targets.length });
    const l = commonLayout(targets);
    return l === undefined ? t("mixed") : tl(l ?? "auto");
  };
}
