"use client";
// Séparateur à glisser entre deux zones de l'éditeur (souris, doigt, ou flèches au clavier) ; double-clic : taille
// par défaut.
import { useRef, type PointerEvent as ReactPointerEvent } from "react";

interface Props {
  /** "col" : séparateur vertical (règle une largeur) ; "row" : horizontal (règle une hauteur). */
  dir: "col" | "row";
  label: string;
  value: number; min: number; max: number;
  /** Nouvelle taille ; `sign` : -1 quand la zone réglée est après le séparateur (glisser vers elle la réduit). */
  onChange: (v: number) => void; sign?: 1 | -1;
  onReset?: () => void;
}

export default function Splitter({ dir, label, value, min, max, onChange, sign = 1, onReset }: Props) {
  const start = useRef<{ p: number; v: number } | null>(null);
  const clamp = (v: number) => Math.round(Math.min(max, Math.max(min, v)));
  const pos = (e: ReactPointerEvent) => (dir === "col" ? e.clientX : e.clientY);
  return (
    <div role="separator" aria-orientation={dir === "col" ? "vertical" : "horizontal"} aria-label={label}
         aria-valuenow={Math.round(value)} aria-valuemin={min} aria-valuemax={max} tabIndex={0}
         className={`ed-split ed-split-${dir}`}
         onPointerDown={(e) => {
           if (e.button !== 0) return;
           e.preventDefault();
           (e.currentTarget as Element).setPointerCapture(e.pointerId);
           start.current = { p: pos(e), v: value };
         }}
         onPointerMove={(e) => { const s = start.current; if (s) onChange(clamp(s.v + sign * (pos(e) - s.p))); }}
         onPointerUp={() => { start.current = null; }} onPointerCancel={() => { start.current = null; }}
         onDoubleClick={onReset}
         onKeyDown={(e) => {
           const step = e.shiftKey ? 64 : 16;
           const d = { ArrowLeft: -step, ArrowUp: -step, ArrowRight: step, ArrowDown: step }[e.key];
           if (d === undefined) return;
           e.preventDefault();
           onChange(clamp(value + sign * d));
         }} />
  );
}
