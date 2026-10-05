"use client";
// Onglet « Cadrage » : mise en page du segment sous la tête de lecture (ou des segments sélectionnés dans la
// timeline), recadrage manuel, puis les réglages du modèle (largeur du jeu, zone de la webcam).
import type { ReactNode } from "react";
import { Crop } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { fmtTime } from "@/lib/panels";
import { commonLayout, type Target } from "@/lib/reframe";
import type { Layout, Montage } from "@/lib/types";
import LayoutIcon from "./LayoutIcon";
import { LAYOUT_CHOICES } from "./ReframeDialog";

interface Props { montage: Montage; targets: Target[]; camsplit: boolean; disabled: boolean;
  onLayout: (layout: Layout | null) => void; onReframe: () => void;
  /** Réglages du modèle (StylePanel, partie cadrage). */
  children: ReactNode; }

export default function FramingPanel({ montage: m, targets, camsplit, disabled, onLayout, onReframe, children }: Props) {
  const t = useTranslations("editor.framing");
  const tl = useTranslations("editor.inspector.layoutOptions");
  const locale = useLocale();
  const current = commonLayout(targets);
  const one = targets.length === 1 ? targets[0].seg : null;
  return (
    <>
      <h3>{targets.length > 1 ? t("segments", { n: targets.length }) : t("segment")}</h3>
      {one && <p className="muted">{t("range", { from: fmtTime(Math.max(0, one.start - m.trim.start), locale),
                                                   to: fmtTime(Math.max(0, one.end - m.trim.start), locale) })}</p>}
      {camsplit ? <p className="muted">{t("camsplit")}</p> : (
        <div className="ed-layouts" role="radiogroup" aria-label={t("layout")}>
          {LAYOUT_CHOICES.map((l) => (
            <button key={l ?? "auto"} type="button" role="radio" aria-checked={current === l} className="ed-layout"
                    disabled={disabled || !targets.length} onClick={() => onLayout(l)}>
              <LayoutIcon layout={l ?? "auto"} className="ed-layout-icon" /><span>{tl(l ?? "auto")}</span>
            </button>
          ))}
        </div>
      )}
      <Button type="button" variant="secondary" size="sm" className="mt-2 w-full" disabled={disabled || targets.length !== 1}
              onClick={onReframe}>
        <Crop aria-hidden="true" />{t("reframe")}
      </Button>
      <p className="muted">{t("help")}</p>
      <h3>{t("template")}</h3>
      {children}
    </>
  );
}
