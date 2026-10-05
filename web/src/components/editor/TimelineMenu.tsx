"use client";
// Menu du clic droit sur la timeline : actions à l'instant cliqué (scinder le cadrage, retirer un passage) et sur
// la sélection (retirer ou masquer des mots, rétablir des passages, mise en page et recadrage, fusionner, supprimer).
import { Combine, Crop, EyeOff, LayoutTemplate, RotateCcw, Scissors, ScissorsLineDashed, Trash2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import type { Dispatch } from "react";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuShortcut,
  DropdownMenuSub, DropdownMenuSubContent, DropdownMenuSubTrigger, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { keptDuration, mergeCuts, wordsCut } from "@/lib/cuts";
import { effectiveLayout } from "@/lib/layout";
import type { HistoryAction } from "@/lib/montage";
import { fmtTime } from "@/lib/panels";
import { commonLayout, targetsFor } from "@/lib/reframe";
import { buildItems, deleteSelection, idsOf, mergeSelection, selCount, splitAt, type Selection, type Track } from "@/lib/timeline";
import type { Cut, EditorData, Layout, Montage } from "@/lib/types";
import LayoutIcon from "./LayoutIcon";
import { LAYOUT_CHOICES } from "./ReframeDialog";

export interface MenuAt { x: number; y: number; time: number; sel: Selection }

interface Props {
  at: MenuAt; data: EditorData; montage: Montage; dispatch: Dispatch<HistoryAction>;
  onSelect: (s: Selection) => void; onClose: () => void;
  /** Mise en page et recadrage (absents en lecture seule ou sans plan). */
  onLayout?: (sel: Selection, layout: Layout | null) => void; onReframe?: (sel: Selection) => void;
}

export default function TimelineMenu({ at, data, montage: m, dispatch, onSelect, onClose, onLayout, onReframe }: Props) {
  const t = useTranslations("editor.timelineMenu");
  const tl = useTranslations("editor.inspector.layoutOptions");
  const locale = useLocale();
  const { time, sel } = at;
  const inClip = time >= m.trim.start && time < m.trim.end;
  const run = (a: HistoryAction | null, clear = false) => { if (a) dispatch(a); if (clear) onSelect(null); onClose(); };
  // un passage coupé ne doit jamais laisser moins de 5 s de clip
  const cutsWith = (span: Cut | null) => {
    if (!span) return null;
    const cuts = mergeCuts(m, [span]);
    return keptDuration({ trim: m.trim, cuts }) >= 5 && JSON.stringify(cuts) !== JSON.stringify(m.cuts) ? cuts : null;
  };
  const here = inClip ? cutsWith({ start: time, end: Math.min(time + 1, m.trim.end) }) : null;
  const wordIds = idsOf(sel, "words"), cutIds = idsOf(sel, "cuts");
  const words = wordIds.length ? cutsWith(wordsCut(data, m, wordIds.map(Number))) : null;
  const one = (track: Track, ids: string[]): Selection => (ids.length ? { track, id: ids[0], ids } : null);
  const items = buildItems(data, m);
  const merge = mergeSelection(sel, items, m,
    { stackSpans: data.stack_spans, autoGame: effectiveLayout(data, m).kind === "game" });
  const multi = !!sel?.groups;
  // « Supprimer » : toute la sélection (mots masqués, passages rétablis, blocs retirés), sauf mots ou coupes seuls
  const remove = sel && (multi || (sel.track !== "words" && sel.track !== "cuts")) ? deleteSelection(sel, items, m) : null;
  const hideWords = deleteSelection(one("words", wordIds), items, m);
  const restore = deleteSelection(one("cuts", cutIds), items, m);
  const framing = idsOf(sel, "framing").length && onLayout ? targetsFor(data, m, sel, time) : [];
  const current = commonLayout(framing);
  const camsplit = effectiveLayout(data, m).kind === "camsplit";
  const n = selCount(sel);
  const split = splitAt(data.plan, m, sel, time);

  return (
    <DropdownMenu open onOpenChange={(o) => { if (!o) onClose(); }} modal={false}>
      <DropdownMenuTrigger asChild><span className="ed-menu-anchor" style={{ left: at.x, top: at.y }} /></DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="ed-layout-menu">
        <DropdownMenuLabel>{t("at", { time: fmtTime(Math.max(0, time - m.trim.start), locale) })}</DropdownMenuLabel>
        <DropdownMenuItem disabled={!split} onSelect={() => run(split, !!sel)}>
          <Scissors aria-hidden="true" />{sel ? t("splitSelection") : t("split")}<DropdownMenuShortcut>C</DropdownMenuShortcut>
        </DropdownMenuItem>
        <DropdownMenuItem disabled={!here} onSelect={() => run(here && { type: "setList", key: "cuts", items: here })}>
          <ScissorsLineDashed aria-hidden="true" />{t("cutHere")}
        </DropdownMenuItem>

        {wordIds.length > 0 && <>
          <DropdownMenuSeparator />
          <DropdownMenuLabel>{t("words", { n: wordIds.length })}</DropdownMenuLabel>
          <DropdownMenuItem disabled={!words} onSelect={() => run(words && { type: "setList", key: "cuts", items: words }, true)}>
            <ScissorsLineDashed aria-hidden="true" />{t("cutWords")}
          </DropdownMenuItem>
          <DropdownMenuItem disabled={!hideWords} onSelect={() => run(hideWords, true)}>
            <EyeOff aria-hidden="true" />{t("hideWords")}
          </DropdownMenuItem>
        </>}

        {cutIds.length > 0 && <>
          <DropdownMenuSeparator />
          <DropdownMenuItem disabled={!restore} onSelect={() => run(restore, true)}>
            <RotateCcw aria-hidden="true" />{t("restore", { n: cutIds.length })}
          </DropdownMenuItem>
        </>}

        {framing.length > 0 && <>
          <DropdownMenuSeparator />
          {!camsplit && (
            <DropdownMenuSub>
              <DropdownMenuSubTrigger><LayoutTemplate aria-hidden="true" />{t("layout", { n: framing.length })}</DropdownMenuSubTrigger>
              <DropdownMenuSubContent className="ed-layout-menu">
                {LAYOUT_CHOICES.map((l) => (
                  <DropdownMenuItem key={l ?? "auto"} data-current={current === l || undefined}
                                    onSelect={() => { onLayout?.(sel, l); onClose(); }}>
                    <LayoutIcon layout={l ?? "auto"} className="ed-layout-icon" />{tl(l ?? "auto")}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuSubContent>
            </DropdownMenuSub>
          )}
          <DropdownMenuItem disabled={framing.length !== 1 || !onReframe} onSelect={() => { onClose(); onReframe?.(sel); }}>
            <Crop aria-hidden="true" />{t("reframe")}<DropdownMenuShortcut>X</DropdownMenuShortcut>
          </DropdownMenuItem>
        </>}

        {(merge || remove) && <DropdownMenuSeparator />}
        {merge && (
          <DropdownMenuItem onSelect={() => run(merge, true)}><Combine aria-hidden="true" />{t("merge")}</DropdownMenuItem>
        )}
        {remove && (
          <DropdownMenuItem variant="destructive" onSelect={() => run(remove, true)}>
            <Trash2 aria-hidden="true" />{multi ? t("deleteAll", { n }) : t("delete")}<DropdownMenuShortcut>Suppr</DropdownMenuShortcut>
          </DropdownMenuItem>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
