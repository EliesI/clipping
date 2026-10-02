"use client";
// Panneau « Style » : modèle de départ et réglages des sous-titres et du titre, chacun réinitialisable.
import type { Dispatch } from "react";
import type { HistoryAction } from "@/lib/montage";
import { styleValue, titleBar } from "@/lib/panels";
import type { EditorData, Montage } from "@/lib/types";
import { Check, Color, Field, FontSelect, Num, Range, Text, type Edit } from "./fields";

interface Props { data: EditorData; montage: Montage; dispatch: Dispatch<HistoryAction>; edit: Edit; }

export default function StylePanel({ data, montage: m, dispatch, edit }: Props) {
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

  return (
    <>
      <h3>Modèle de départ</h3>
      <Field label="Modèle" id="style-template">
        <select id="style-template" value={m.style.template} onChange={(e) => dispatch({ type: "setTemplate", name: e.target.value })}>
          {Object.keys(data.templates).map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
      </Field>
      <p className="muted">Changer de modèle efface les réglages ci-dessous.</p>

      <h3>Sous-titres</h3>
      <FontSelect label="Police" fonts={data.fonts} font={val<string>("font")} bold={!!val<boolean>("bold")}
                  onChange={(f) => { set("font", f.ass); set("bold", f.bold, "font"); }} reset={reset("font", "bold")} />
      <Num label="Taille" value={val<number>("size")} min={20} max={300} onChange={(v) => set("size", Math.round(v))} reset={reset("size")} />
      <Color label="Couleur" value={val<string>("color")} onChange={(v) => set("color", v)} reset={reset("color")} />
      <Field label="Mot prononcé" id="style-highlight" reset={reset("highlight")}>
        <input id="style-highlight" type="checkbox" checked={highlight != null} title="Mettre en valeur le mot prononcé"
               onChange={(e) => set("highlight", e.target.checked ? "#FFD400" : null)} />
        {highlight != null && <input type="color" aria-label="Couleur du mot prononcé" value={highlight}
                                     onChange={(e) => set("highlight", e.target.value.toUpperCase())} />}
      </Field>
      <Range label="Contour" min={0} max={14} value={val<number>("outline")} onChange={(v) => set("outline", v)} reset={reset("outline")} />
      <Range label="Ombre" min={0} max={12} value={val<number>("shadow")} onChange={(v) => set("shadow", v)} reset={reset("shadow")} />
      <Range label="Ombre douce" min={0} max={20} value={val<number>("shadow_blur")} onChange={(v) => set("shadow_blur", v)} reset={reset("shadow_blur")} />
      <Range label="Espacement" min={-10} max={10} value={val<number>("spacing")} onChange={(v) => set("spacing", v)} reset={reset("spacing")} />
      <Range label="Position verticale" min={200} max={1800} step={2} value={val<number>("y")} onChange={(v) => set("y", v)} reset={reset("y")} />
      <Num label="Mots à la fois" value={val<number>("words_per_group")} min={1} max={6}
           onChange={(v) => set("words_per_group", Math.round(v))} reset={reset("words_per_group")} />
      <Num label="Caractères max" value={val<number>("max_chars")} min={4} max={40}
           onChange={(v) => set("max_chars", Math.round(v))} reset={reset("max_chars")} />
      <Field label="Casse" id="style-case" reset={reset("uppercase", "lowercase")}>
        <select id="style-case" value={casse} onChange={(e) => {
          const v = e.target.value;
          set("uppercase", v === "up", "case"); set("lowercase", v === "low", "case");
        }}>
          <option value="up">MAJUSCULES</option>
          <option value="low">minuscules</option>
          <option value="keep">telle quelle</option>
        </select>
      </Field>

      <h3>Titre</h3>
      <Check label="Titre affiché" value={m.title.enabled !== false} onChange={(v) => dispatch({ type: "setTitle", patch: { enabled: v } })}
             reset={{ disabled: m.title.enabled == null, onClick: () => dispatch({ type: "setTitle", patch: { enabled: null } }) }} />
      <Text label="Texte du titre" value={m.title.text ?? data.clip.title} maxLength={200} multiline
            onChange={(v) => edit("title.text", { type: "setTitle", patch: { text: v } })}
            reset={{ disabled: m.title.text == null, onClick: () => dispatch({ type: "setTitle", patch: { text: null } }) }} />
      <Num label="Taille du titre" value={Number(tb.size ?? 72)} min={20} max={200}
           onChange={(v) => setTitleBar("size", Math.round(v))} reset={resetTitleBar("size")} />
      <Range label="Position du titre" min={0} max={900} step={2} value={Number(tb.margin_v ?? 220)}
             onChange={(v) => setTitleBar("margin_v", v)} reset={resetTitleBar("margin_v")} />
    </>
  );
}
