"use client";
// Réglages du modèle, en trois parties (onglets de l'éditeur) : « style » (modèle avec aperçu au survol, titre),
// « framing » (jeu sur fond flou, zone de webcam), « subtitles » (apparence des sous-titres), chacun réinitialisable.
import { useEffect, useState, type Dispatch } from "react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { putVideoCam } from "@/lib/api";
import { effectiveLayout, gameBand, templateAction, templateConfig } from "@/lib/layout";
import type { HistoryAction } from "@/lib/montage";
import { DEFAULT_HIGHLIGHT, styleValue, titleBar } from "@/lib/panels";
import type { EditorData, Montage } from "@/lib/types";
import CamPicker from "./CamPicker";
import { Check, Choice, Color, Field, FontSelect, Num, Range, Text, type Edit } from "./fields";
import TemplateCards from "./TemplateCards";

const SECTIONS_KEY = "clipy.editor.styleSections";

interface Props { data: EditorData; montage: Montage; dispatch: Dispatch<HistoryAction>; edit: Edit;
  time: number; onHoverTemplate: (name: string | null) => void; readOnly?: boolean;
  /** Fenêtre de la zone webcam, aussi ouverte depuis la fenêtre de recadrage. */
  camOpen: boolean; setCamOpen: (open: boolean) => void;
  part: "style" | "framing" | "subtitles"; }

export default function StylePanel({ data, montage: m, dispatch, edit, time, onHoverTemplate, readOnly, camOpen, setCamOpen, part }: Props) {
  const tc = useTranslations("editor.cam");
  // sections ouvertes, mémorisées dans le navigateur (au départ : le modèle)
  const [open, setOpen] = useState<string[]>(() => {
    try { return JSON.parse(localStorage.getItem(SECTIONS_KEY) ?? "null") ?? ["template", "title"]; } catch { return ["template", "title"]; }
  });
  useEffect(() => { try { localStorage.setItem(SECTIONS_KEY, JSON.stringify(open)); } catch { /* non mémorisé */ } }, [open]);
  const t = useTranslations("editor.style");
  const o = m.style.overrides;
  const has = (...fields: string[]) => fields.some((f) => Object.prototype.hasOwnProperty.call(o, f));
  const val = <T,>(field: string) => styleValue(data, m, field) as T;
  const set = (field: string, value: unknown, key = field) => edit(key, { type: "setStyle", field, value });
  // réinitialise un ou plusieurs champs en une seule annulation
  const reset = (...fields: string[]) => ({
    disabled: !has(...fields),
    onClick: () => fields.filter((f) => has(f)).forEach((field, i) => dispatch({ type: "resetStyle", field, merge: i > 0 })),
  });
  const tb = titleBar(data, m);
  const setTitleBar = (field: string, value: unknown) =>
    edit(`title_bar.${field}`, { type: "setStyle", field: "title_bar", value: { ...((o.title_bar ?? {}) as object), [field]: value } });
  const resetTitleBar = (field: string) => {
    const cur = (o.title_bar ?? {}) as Record<string, unknown>;
    return {
      disabled: !(field in cur),
      onClick: () => {
        const rest = { ...cur };
        delete rest[field];
        dispatch(Object.keys(rest).length ? { type: "setStyle", field: "title_bar", value: rest } : { type: "resetStyle", field: "title_bar" });
      },
    };
  };
  const highlight = val<string | null>("highlight");
  const upper = val<boolean>("uppercase"), lower = val<boolean>("lowercase");
  const casse = upper ? "up" : lower ? "low" : "keep";
  const subsOn = val<boolean | undefined>("subtitles") !== false;
  const eff = effectiveLayout(data, m);
  const showBand = eff.kind === "game" || m.framing.some((s) => s.layout === "GAME");
  const band = gameBand(templateConfig(data, m));
  const shareCam = (box: number[] | null, all: boolean) => {
    if (all) putVideoCam(data.video.id, box).catch(() => toast.error(tc("failed")));
  };

  const templateBody = (<>
      <TemplateCards templates={data.templates} current={m.style.template} onHover={onHoverTemplate} disabled={readOnly}
                     onPick={(name) => { onHoverTemplate(null); if (name !== m.style.template) dispatch(templateAction(data, m, name)); }} />
      <p className="muted">{t("templateHelp")}</p>
  </>);
  const layoutBody = (<>
      {showBand && (
        <Range label={t("gameBand")} min={50} max={100} value={Math.round(band.frac * 100)}
               onChange={(v) => set("game_band", { ...((o.game_band ?? {}) as object), frac: Math.round(v) / 100 })}
               reset={reset("game_band")} />
      )}
      <Field label={t("camZone")} id="style-cam">
        <Button id="style-cam" variant="outline" size="sm" disabled={readOnly || !data.source_available}
                title={t("camZoneHelp")} onClick={() => setCamOpen(true)}>{t("camZoneButton")}</Button>
      </Field>

  </>);
  const subtitlesBody = (<>
      <Field label={t("subtitlesShown")} id="style-subtitles" reset={reset("subtitles")}>
        <Switch id="style-subtitles" checked={subsOn} onCheckedChange={(on) => set("subtitles", on)} />
      </Field>
      <fieldset disabled={!subsOn} className="ed-subs">
      <FontSelect label={t("font")} fonts={data.fonts} font={val<string>("font")} bold={!!val<boolean>("bold")}
                  onChange={(f) => { set("font", f.ass); set("bold", f.bold, "font"); }} reset={reset("font", "bold")} />
      <Num label={t("size")} value={val<number>("size")} min={20} max={300} onChange={(v) => set("size", Math.round(v))} reset={reset("size")} />
      <Color label={t("color")} value={val<string>("color")} onChange={(v) => set("color", v)} reset={reset("color")} />
      <Field label={t("highlight")} id="style-highlight" reset={reset("highlight")}>
        <Switch id="style-highlight" checked={highlight != null} title={t("highlightHint")}
                onCheckedChange={(on) => set("highlight", on ? DEFAULT_HIGHLIGHT : null)} />
        {highlight != null && <input type="color" className="ed-color" aria-label={t("highlightColor")} value={highlight}
                                     onChange={(e) => set("highlight", e.target.value.toUpperCase())} />}
      </Field>
      <Range label={t("outline")} min={0} max={14} value={val<number>("outline")} onChange={(v) => set("outline", v)} reset={reset("outline")} />
      <Range label={t("shadow")} min={0} max={12} value={val<number>("shadow")} onChange={(v) => set("shadow", v)} reset={reset("shadow")} />
      <Range label={t("shadowBlur")} min={0} max={20} value={val<number>("shadow_blur")} onChange={(v) => set("shadow_blur", v)} reset={reset("shadow_blur")} />
      <Range label={t("spacing")} min={-10} max={10} value={val<number>("spacing")} onChange={(v) => set("spacing", v)} reset={reset("spacing")} />
      <Range label={t("y")} min={200} max={1800} step={2} value={val<number>("y")} onChange={(v) => set("y", v)} reset={reset("y")} />
      <Num label={t("wordsPerGroup")} value={val<number>("words_per_group")} min={1} max={6}
           onChange={(v) => set("words_per_group", Math.round(v))} reset={reset("words_per_group")} />
      <Num label={t("maxChars")} value={val<number>("max_chars")} min={4} max={40}
           onChange={(v) => set("max_chars", Math.round(v))} reset={reset("max_chars")} />
      <Field label={t("case")} id="style-case" reset={reset("uppercase", "lowercase")}>
        <Choice id="style-case" value={casse} onChange={(v) => { set("uppercase", v === "up", "case"); set("lowercase", v === "low", "case"); }}
                options={[{ value: "up", label: t("caseUp") }, { value: "low", label: t("caseLow") }, { value: "keep", label: t("caseKeep") }]} />
      </Field>
      </fieldset>
  </>);
  const titleBody = (<>
      <Check label={t("titleShown")} value={m.title.enabled !== false} onChange={(v) => dispatch({ type: "setTitle", patch: { enabled: v } })}
             reset={{ disabled: m.title.enabled == null, onClick: () => dispatch({ type: "setTitle", patch: { enabled: null } }) }} />
      <Text label={t("titleText")} value={m.title.text ?? data.clip.title} maxLength={200} multiline
            onChange={(v) => edit("title.text", { type: "setTitle", patch: { text: v } })}
            reset={{ disabled: m.title.text == null, onClick: () => dispatch({ type: "setTitle", patch: { text: null } }) }} />
      <Num label={t("titleSize")} value={Number(tb.size ?? 72)} min={20} max={200}
           onChange={(v) => setTitleBar("size", Math.round(v))} reset={resetTitleBar("size")} />
      <Range label={t("titlePosition")} min={0} max={900} step={2} value={Number(tb.margin_v ?? 220)}
             onChange={(v) => setTitleBar("margin_v", v)} reset={resetTitleBar("margin_v")} />
  </>);

  return (
    <>
      {part === "framing" && layoutBody}
      {part === "subtitles" && (
        <Accordion type="multiple" value={open} onValueChange={setOpen} className="ed-sections">
          <AccordionItem value="subtitles">
            <AccordionTrigger>{t("subtitlesLook")}</AccordionTrigger>
            <AccordionContent>{subtitlesBody}</AccordionContent>
          </AccordionItem>
        </Accordion>
      )}
      {part === "style" && (
        <Accordion type="multiple" value={open} onValueChange={setOpen} className="ed-sections">
          <AccordionItem value="template">
            <AccordionTrigger>{t("template")}</AccordionTrigger>
            <AccordionContent>{templateBody}</AccordionContent>
          </AccordionItem>
          <AccordionItem value="title">
            <AccordionTrigger>{t("title")}</AccordionTrigger>
            <AccordionContent>{titleBody}</AccordionContent>
          </AccordionItem>
        </Accordion>
      )}
      {/* hors des sections : aussi ouverte depuis la fenêtre de recadrage, section repliée ou non */}
      {camOpen && (
        <CamPicker open videoId={data.video.id} time={time} width={data.video.width} height={data.video.height}
                   camH={templateConfig(data, m).camsplit?.cam_h ?? 608}
                   initial={m.cam_box ?? data.video.cam_box ?? null} onClose={() => setCamOpen(false)}
                   onApply={(box, all) => { dispatch({ type: "setCamBox", box }); shareCam(box, all); setCamOpen(false); }}
                   onNone={(all) => { dispatch({ type: "setCamBox", box: [] }); shareCam([], all); setCamOpen(false); }}
                   onReset={m.cam_box != null ? () => { dispatch({ type: "setCamBox", box: null }); setCamOpen(false); } : undefined} />
      )}
    </>
  );
}
