"use client";
// Colonne « Transcription » (montage par le texte, comme Opus Clip et Descript) : le texte du clip, mot à mot.
// Clic sur un mot : la lecture y va ; glisser (ou Maj + clic) : sélection de mots, puis Couper, Masquer des
// sous-titres ou Corriger. Les pauses s'affichent en pastilles (« 0,44 s ») qu'un clic coupe ou rétablit ; les mots
// coupés restent visibles, barrés. « Nettoyage » coupe en un clic les silences et les « euh ».
import { useEffect, useMemo, useRef, useState, type Dispatch } from "react";
import { ChevronDown, EyeOff, Eye, Pencil, RotateCcw, ScissorsLineDashed, Sparkles } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { fillerCuts, keptDuration, mergeCuts, silenceCuts } from "@/lib/cuts";
import type { HistoryAction } from "@/lib/montage";
import { rewritePhrase } from "@/lib/phrases";
import type { Cut, EditorData, Montage, WordEdit } from "@/lib/types";

interface Props { data: EditorData; montage: Montage; time: number; playing: boolean; readOnly: boolean;
  dispatch: Dispatch<HistoryAction>; onSeek: (t: number) => void; }

interface W { i: number; text: string; s: number; e: number; hidden: boolean; cut: boolean }

const PAUSE_S = 0.3;      // pause affichée entre deux mots
const MARGIN_S = 0.06;    // marge gardée autour des mots quand on coupe une pause

const inCut = (cuts: Cut[], t: number) => cuts.some((c) => c.start - 1e-6 <= t && t < c.end - 1e-6);

export default function Transcript({ data, montage: m, time, playing, readOnly, dispatch, onSeek }: Props) {
  const t = useTranslations("editor.transcript");
  const locale = useLocale();
  const words: W[] = useMemo(() => data.words.map((w, k) => {
    const i = data.word_offset + k, e = m.words[String(i)] ?? {};
    const s = e.start ?? w.s, en = e.end ?? w.e;
    return { i, text: (e.text ?? w.w).trim(), s, e: en, hidden: !!e.hidden, cut: inCut(m.cuts, (s + en) / 2) };
  }).filter((w) => w.text && (w.s + w.e) / 2 >= m.trim.start && (w.s + w.e) / 2 < m.trim.end)
    .sort((a, b) => a.s - b.s), [data, m]);

  // sélection : indices (dans `words`) de l'ancre et de l'extrémité
  const [sel, setSel] = useState<{ a: number; b: number } | null>(null);
  // appui sur un mot : sans mouvement, la lecture y va au relâchement ; en glissant, sélection
  const pressed = useRef<{ a: number; moved: boolean; s: number } | null>(null);
  const seekRef = useRef(onSeek);
  useEffect(() => { seekRef.current = onSeek; }, [onSeek]);
  const [editing, setEditing] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const lo = sel ? Math.min(sel.a, sel.b) : -1, hi = sel ? Math.max(sel.a, sel.b) : -1;
  const chosen = sel ? words.slice(lo, hi + 1) : [];
  const current = words.findIndex((w) => time >= w.s && time < w.e);

  // pendant la lecture, le mot lu reste visible
  useEffect(() => {
    if (!playing || current < 0) return;
    box.current?.querySelector(`[data-w="${current}"]`)?.scrollIntoView({ block: "nearest" });
  }, [current, playing]);
  useEffect(() => {
    const up = () => {
      const p = pressed.current;
      pressed.current = null;
      if (p && !p.moved) seekRef.current(p.s);
    };
    window.addEventListener("pointerup", up);
    return () => window.removeEventListener("pointerup", up);
  }, []);

  const cut = (spans: Cut[]) => {
    const cuts = mergeCuts(m, spans);
    if (!spans.length || JSON.stringify(cuts) === JSON.stringify(m.cuts)) { toast.info(t("nothingToCut")); return false; }
    if (keptDuration({ trim: m.trim, cuts }) < 5) { toast.error(t("tooShort")); return false; }
    dispatch({ type: "setList", key: "cuts", items: cuts });
    return true;
  };
  const restore = (lo: number, hi: number) =>
    dispatch({ type: "setList", key: "cuts", items: m.cuts.filter((c) => c.end <= lo + 1e-6 || c.start >= hi - 1e-6) });

  const down = (k: number) => (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    if (e.shiftKey && sel) { setSel({ a: sel.a, b: k }); return; }
    pressed.current = { a: k, moved: false, s: words[k].s };
    setSel(null);
  };
  const enter = (k: number) => () => {
    const p = pressed.current;
    if (!p || p.a === k && !p.moved) return;
    p.moved = true;
    setSel({ a: p.a, b: k });
  };
  const allCut = chosen.length > 0 && chosen.every((w) => w.cut);
  const allHidden = chosen.length > 0 && chosen.every((w) => w.hidden);
  const doCut = () => {
    if (!chosen.length) return;
    if (allCut) restore(chosen[0].s, chosen[chosen.length - 1].e);
    else if (cut([{ start: chosen[0].s, end: chosen[chosen.length - 1].e }])) setSel(null);
  };
  const doHide = () => {
    const ws = { ...m.words };
    for (const w of chosen) {
      const e: WordEdit = { ...(ws[String(w.i)] ?? {}), hidden: !allHidden };
      if (!e.hidden) delete e.hidden;
      if (Object.keys(e).length) ws[String(w.i)] = e; else delete ws[String(w.i)];
    }
    dispatch({ type: "setWords", words: ws });
  };
  const doEdit = (text: string) => {
    if (!chosen.length) return;
    const phrase = { kind: "subtitle" as const, words: chosen.map((w) => w.i), start: chosen[0].s, end: chosen[chosen.length - 1].e };
    dispatch({ type: "setWords", words: rewritePhrase(data, m, phrase, text) });
    setEditing(null); setSel(null);
  };

  const fmtGap = (g: number) => `${g.toLocaleString(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} s`;
  const out: React.ReactNode[] = [];
  words.forEach((w, k) => {
    const prev = words[k - 1];
    if (prev) {
      const gap = w.s - prev.e;
      const breakLine = gap > 2 || (gap > 0.7 && /[.?!…]$/.test(prev.text));
      if (gap >= PAUSE_S) {
        const a = prev.e + MARGIN_S, b = w.s - MARGIN_S;
        const isCut = inCut(m.cuts, (a + b) / 2);
        out.push(
          <button key={`p${k}`} type="button" className="tr-pause" data-cut={isCut || undefined} disabled={readOnly}
                  title={isCut ? t("pauseRestore") : t("pauseCut")}
                  onClick={() => (isCut ? restore(a, b) : cut([{ start: a, end: b }]))}>{fmtGap(gap)}</button>);
      }
      if (breakLine) out.push(<span key={`b${k}`} className="tr-break" />);
    }
    const on = k >= lo && k <= hi;
    out.push(
      <span key={w.i} data-w={k} className="tr-word" data-cut={w.cut || undefined} data-hidden={w.hidden || undefined}
            data-current={k === current || undefined} data-selected={on || undefined}
            onPointerDown={down(k)} onPointerEnter={enter(k)}>
        {w.text}
      </span>, " ");
  });

  return (
    <section className="tr" aria-label={t("label")}>
      <div className="tr-head">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button type="button" variant="secondary" size="sm" disabled={readOnly}>
              <Sparkles aria-hidden="true" />{t("cleanup")}<ChevronDown aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            <DropdownMenuItem onSelect={() => cut(silenceCuts(data, m))}>{t("silences")}</DropdownMenuItem>
            <DropdownMenuItem onSelect={() => cut(fillerCuts(data, m))}>{t("fillers")}</DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem disabled={!m.cuts.length} onSelect={() => dispatch({ type: "setList", key: "cuts", items: [] })}>
              {t("restoreAll")}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        {m.cuts.length > 0 && <span className="muted">{t("cutCount", { n: m.cuts.length })}</span>}
      </div>

      {chosen.length > 0 && !readOnly && (
        <div className="tr-bar" role="toolbar" aria-label={t("selection", { n: chosen.length })}>
          {editing !== null ? (
            <form className="tr-edit" onSubmit={(e) => { e.preventDefault(); doEdit(editing); }}>
              <input autoFocus value={editing} aria-label={t("fix")} onChange={(e) => setEditing(e.target.value)}
                     onKeyDown={(e) => { if (e.key === "Escape") setEditing(null); }} />
              <Button type="submit" size="sm">{t("apply")}</Button>
            </form>
          ) : <>
            <span className="muted">{t("selection", { n: chosen.length })}</span>
            <Button type="button" size="sm" variant="secondary" onClick={doCut}>
              {allCut ? <RotateCcw aria-hidden="true" /> : <ScissorsLineDashed aria-hidden="true" />}{allCut ? t("restore") : t("cut")}
            </Button>
            <Button type="button" size="sm" variant="secondary" onClick={doHide}>
              {allHidden ? <Eye aria-hidden="true" /> : <EyeOff aria-hidden="true" />}{allHidden ? t("show") : t("hide")}
            </Button>
            <Button type="button" size="sm" variant="secondary" onClick={() => setEditing(chosen.map((w) => w.text).join(" "))}>
              <Pencil aria-hidden="true" />{t("fix")}
            </Button>
          </>}
        </div>
      )}

      <div ref={box} className="tr-text" tabIndex={0} aria-label={t("text")}
           onKeyDown={(e) => {
             if ((e.key === "Delete" || e.key === "Backspace") && chosen.length && !editing) { e.preventDefault(); e.stopPropagation(); doCut(); }
             if (e.key === "Escape") setSel(null);
           }}>
        {words.length ? out : <p className="muted">{t("empty")}</p>}
      </div>
      <p className="tr-help muted">{t("help")}</p>
    </section>
  );
}
