"use client";
// Champs des panneaux : une ligne « libellé + contrôle (+ bouton) », le libellé associé au contrôle.
import { useId, useState } from "react";
import type { ReactNode } from "react";
import type { Action } from "@/lib/montage";
import type { FontInfo } from "@/lib/types";

/** Retouche continue d'un champ : les modifications successives d'un même champ forment une seule annulation. */
export type Edit = (key: string, action: Action) => void;

export function Field({ label, id, children, reset }: { label: string; id?: string; children: ReactNode;
  reset?: { onClick: () => void; disabled: boolean } }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="field-ctrl">
        {children}
        {reset && <button type="button" className="reset" title="Revenir à la valeur du modèle" aria-label={`Réinitialiser ${label}`}
                          disabled={reset.disabled} onClick={reset.onClick}>↺</button>}
      </div>
    </div>
  );
}

/** Champ numérique : la saisie en cours (« 12, », « - ») reste affichée, seule une valeur valide est envoyée. */
export function Num({ label, value, onChange, step = 1, min, max, reset }: { label: string; value: number;
  onChange: (v: number) => void; step?: number; min?: number; max?: number; reset?: { onClick: () => void; disabled: boolean } }) {
  const id = useId();
  const [draft, setDraft] = useState<string | null>(null);
  const decimals = step < 1 ? Math.max(0, -Math.floor(Math.log10(step))) : 0;
  return (
    <Field label={label} id={id} reset={reset}>
      <input id={id} type="number" step={step} min={min} max={max}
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
  onChange: (v: number) => void; min: number; max: number; step?: number; format?: (v: number) => string;
  reset?: { onClick: () => void; disabled: boolean } }) {
  const id = useId();
  return (
    <Field label={label} id={id} reset={reset}>
      <input id={id} type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} />
      <span className="range-val">{format ? format(value) : value}</span>
    </Field>
  );
}

export function Color({ label, value, onChange, reset }: { label: string; value: string; onChange: (v: string) => void;
  reset?: { onClick: () => void; disabled: boolean } }) {
  const id = useId();
  return (
    <Field label={label} id={id} reset={reset}>
      <input id={id} type="color" value={value} onChange={(e) => onChange(e.target.value.toUpperCase())} />
    </Field>
  );
}

export function Check({ label, value, onChange, reset }: { label: string; value: boolean; onChange: (v: boolean) => void;
  reset?: { onClick: () => void; disabled: boolean } }) {
  const id = useId();
  return (
    <Field label={label} id={id} reset={reset}>
      <input id={id} type="checkbox" checked={value} onChange={(e) => onChange(e.target.checked)} />
    </Field>
  );
}

export function Text({ label, value, onChange, maxLength, multiline, reset }: { label: string; value: string;
  onChange: (v: string) => void; maxLength?: number; multiline?: boolean; reset?: { onClick: () => void; disabled: boolean } }) {
  const id = useId();
  return (
    <Field label={label} id={id} reset={reset}>
      {multiline
        ? <textarea id={id} rows={2} value={value} maxLength={maxLength} onChange={(e) => onChange(e.target.value)} />
        : <input id={id} type="text" value={value} maxLength={maxLength} onChange={(e) => onChange(e.target.value)} />}
    </Field>
  );
}

/** Police parmi celles du rendu ; une police installée inconnue de la liste reste proposée telle quelle. */
export function FontSelect({ label, fonts, font, bold, onChange, reset }: { label: string; fonts: FontInfo[]; font: string;
  bold: boolean; onChange: (f: FontInfo) => void; reset?: { onClick: () => void; disabled: boolean } }) {
  const id = useId();
  let current = fonts.findIndex((f) => f.ass === font && f.bold === bold);
  if (current < 0) current = fonts.findIndex((f) => f.ass === font);
  return (
    <Field label={label} id={id} reset={reset}>
      <select id={id} value={current < 0 ? "autre" : String(current)}
              onChange={(e) => { const f = fonts[Number(e.target.value)]; if (f) onChange(f); }}>
        {current < 0 && <option value="autre">{font}</option>}
        {fonts.map((f, i) => <option key={f.label} value={String(i)}>{f.label}</option>)}
      </select>
    </Field>
  );
}
