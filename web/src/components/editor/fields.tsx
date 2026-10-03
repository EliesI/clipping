"use client";
// Champs des panneaux : une ligne « libellé + contrôle (+ bouton) », le libellé associé au contrôle.
// Contrôles des composants ui/* : 40 px de haut sous 768 px (cibles tactiles), plus compacts au-dessus.
import { useId, useState } from "react";
import type { ReactNode } from "react";
import { useTranslations } from "next-intl";
import { RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import type { Action } from "@/lib/montage";
import type { FontInfo } from "@/lib/types";

/** Retouche continue d'un champ : les modifications successives d'un même champ forment une seule annulation. */
export type Edit = (key: string, action: Action) => void;

type Reset = { onClick: () => void; disabled: boolean };

/** Hauteur compacte au-dessus de 768 px (40 px en dessous, cibles tactiles). */
const COMPACT = "md:h-8";

export function Field({ label, id, children, reset }: { label: string; id?: string; children: ReactNode; reset?: Reset }) {
  const t = useTranslations("editor.fields");
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="field-ctrl">
        {children}
        {reset && (
          <Button type="button" variant="ghost" size="icon" className="ms-auto md:size-8" title={t("resetHint")}
                  aria-label={t("reset", { label })} disabled={reset.disabled} onClick={reset.onClick}>
            <RotateCcw aria-hidden="true" />
          </Button>
        )}
      </div>
    </div>
  );
}

export interface Option { value: string; label: string; disabled?: boolean }

/** Liste déroulante (Radix Select : pas de valeur vide, d'où une valeur de remplacement pour « aucune »). */
export function Choice({ id, value, options, onChange }: { id: string; value: string; options: Option[];
  onChange: (v: string) => void }) {
  const EMPTY = "__aucun__";
  const enc = (v: string) => (v === "" ? EMPTY : v);
  return (
    <Select value={enc(value)} onValueChange={(v) => onChange(v === EMPTY ? "" : v)}>
      <SelectTrigger id={id} size="sm" className={`w-full min-w-0 ${COMPACT}`}><SelectValue /></SelectTrigger>
      <SelectContent>
        {options.map((o) => <SelectItem key={o.value} value={enc(o.value)} disabled={o.disabled}>{o.label}</SelectItem>)}
      </SelectContent>
    </Select>
  );
}

/** Champ numérique : la saisie en cours (« 12, », « - ») reste affichée, seule une valeur valide est envoyée. */
export function Num({ label, value, onChange, step = 1, min, max, reset }: { label: string; value: number;
  onChange: (v: number) => void; step?: number; min?: number; max?: number; reset?: Reset }) {
  const id = useId();
  const [draft, setDraft] = useState<string | null>(null);
  const decimals = step < 1 ? Math.max(0, -Math.floor(Math.log10(step))) : 0;
  return (
    <Field label={label} id={id} reset={reset}>
      <Input id={id} type="number" step={step} min={min} max={max} className={COMPACT}
             value={draft ?? (Number.isFinite(value) ? +value.toFixed(decimals) : "")}
             onChange={(e) => {
               setDraft(e.target.value);
               const v = parseFloat(e.target.value.replace(",", "."));
               if (Number.isFinite(v)) onChange(v);
             }}
             onBlur={() => setDraft(null)} />
    </Field>
  );
}

export function Range({ label, value, onChange, min, max, step = 1, format, reset }: { label: string; value: number;
  onChange: (v: number) => void; min: number; max: number; step?: number; format?: (v: number) => string; reset?: Reset }) {
  const id = useId();
  return (
    <Field label={label} id={id} reset={reset}>
      <input id={id} type="range" className="ed-range" min={min} max={max} step={step} value={value}
             onChange={(e) => onChange(Number(e.target.value))} />
      <span className="range-val">{format ? format(value) : value}</span>
    </Field>
  );
}

export function Color({ label, value, onChange, reset }: { label: string; value: string; onChange: (v: string) => void;
  reset?: Reset }) {
  const id = useId();
  return (
    <Field label={label} id={id} reset={reset}>
      <input id={id} type="color" className="ed-color" value={value} onChange={(e) => onChange(e.target.value.toUpperCase())} />
    </Field>
  );
}

export function Check({ label, value, onChange, reset }: { label: string; value: boolean; onChange: (v: boolean) => void;
  reset?: Reset }) {
  const id = useId();
  return (
    <Field label={label} id={id} reset={reset}>
      <Switch id={id} checked={value} onCheckedChange={onChange} />
    </Field>
  );
}

export function Text({ label, value, onChange, maxLength, multiline, reset }: { label: string; value: string;
  onChange: (v: string) => void; maxLength?: number; multiline?: boolean; reset?: Reset }) {
  const id = useId();
  return (
    <Field label={label} id={id} reset={reset}>
      {multiline
        ? <Textarea id={id} rows={2} value={value} maxLength={maxLength} className="min-h-16 resize-y" onChange={(e) => onChange(e.target.value)} />
        : <Input id={id} type="text" value={value} maxLength={maxLength} className={COMPACT} onChange={(e) => onChange(e.target.value)} />}
    </Field>
  );
}

/** Police parmi celles du rendu ; une police installée inconnue de la liste reste proposée telle quelle. */
export function FontSelect({ label, fonts, font, bold, onChange, reset }: { label: string; fonts: FontInfo[]; font: string;
  bold: boolean; onChange: (f: FontInfo) => void; reset?: Reset }) {
  const id = useId();
  let current = fonts.findIndex((f) => f.ass === font && f.bold === bold);
  if (current < 0) current = fonts.findIndex((f) => f.ass === font);
  const options: Option[] = [...(current < 0 ? [{ value: "autre", label: font }] : []),
    ...fonts.map((f, i) => ({ value: String(i), label: f.label }))];
  return (
    <Field label={label} id={id} reset={reset}>
      <Choice id={id} value={current < 0 ? "autre" : String(current)} options={options}
              onChange={(v) => { const f = fonts[Number(v)]; if (f) onChange(f); }} />
    </Field>
  );
}
