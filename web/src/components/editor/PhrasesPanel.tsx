"use client";
// Onglet « Texte » : les sous-titres phrase par phrase, comme le rendu les découpe. Réécrire une phrase retouche ses
// mots (validé en quittant le champ ou par Entrée, Échap annule) ; clic sur l'heure : la tête de lecture y va.
// Montage par le texte : couper une phrase retire son passage de la vidéo ; blancs et « euh » en un clic.
import { useState, type Dispatch } from "react";
import { EyeOff, ScissorsLineDashed } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { fillerCuts, keptDuration, mergeCuts, silenceCuts } from "@/lib/cuts";
import { useLocale, useTranslations } from "next-intl";
import type { HistoryAction } from "@/lib/montage";
import { fmtTime } from "@/lib/panels";
import { hidePhrase, phraseText, rewritePhrase } from "@/lib/phrases";
import type { Cut, EditorData, Montage, Phrase } from "@/lib/types";

/** Ajoute des passages coupés (une seule annulation) ; refusé si le clip passait sous 5 s. */
function useCutter(montage: Montage, dispatch: Dispatch<HistoryAction>) {
  const t = useTranslations("editor.phrases");
  return (spans: Cut[]) => {
    const cuts = mergeCuts(montage, spans);
    if (!spans.length || JSON.stringify(cuts) === JSON.stringify(montage.cuts)) { toast.info(t("nothingToCut")); return; }
    if (keptDuration({ trim: montage.trim, cuts }) < 5) { toast.error(t("tooShort")); return; }
    dispatch({ type: "setList", key: "cuts", items: cuts });
  };
}

interface Props { data: EditorData; montage: Montage; phrases: Phrase[] | null; time: number;
  dispatch: Dispatch<HistoryAction>; onSeek: (t: number) => void; }

export default function PhrasesPanel({ data, montage, phrases, time, dispatch, onSeek }: Props) {
  const t = useTranslations("editor.phrases");
  const locale = useLocale();
  const cut = useCutter(montage, dispatch);
  if (phrases === null) return <p className="muted">{t("loading")}</p>;
  const subsOff = phrases.length === 0;
  const removed = montage.trim.end - montage.trim.start - keptDuration(montage);
  return (
    <>
      <div className="ed-cut-tools">
        <Button type="button" variant="outline" size="sm" title={t("silencesHint")}
                onClick={() => cut(silenceCuts(data, montage))}>{t("silences")}</Button>
        <Button type="button" variant="outline" size="sm" title={t("fillersHint")}
                onClick={() => cut(fillerCuts(data, montage))}>{t("fillers")}</Button>
      </div>
      {montage.cuts.length > 0 && (
        <p className="ed-cut-summary">
          {t("cutSummary", { n: montage.cuts.length, duration: fmtTime(removed, locale) })}
          <Button type="button" variant="ghost" size="sm" onClick={() => dispatch({ type: "setList", key: "cuts", items: [] })}>
            {t("restoreAll")}
          </Button>
        </p>
      )}
      <p className="muted">{t(subsOff ? "empty" : "help")}</p>
      <ol className="ed-phrases">
        {phrases.map((p) => (
          <PhraseRow key={`${p.words[0]}-${p.words.length}`} data={data} montage={montage} phrase={p}
                     current={time >= p.start && time < p.end + 0.2} dispatch={dispatch} onSeek={onSeek}
                     onCut={() => cut([{ start: p.start, end: p.end }])} />
        ))}
      </ol>
    </>
  );
}

function PhraseRow({ data, montage, phrase, current, dispatch, onSeek, onCut }: { data: EditorData; montage: Montage;
  phrase: Phrase; current: boolean; dispatch: Dispatch<HistoryAction>; onSeek: (t: number) => void; onCut: () => void }) {
  const t = useTranslations("editor.phrases");
  const locale = useLocale();
  const text = phraseText(data, montage, phrase);
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    if (draft !== null && draft.trim() !== text)
      dispatch({ type: "setWords", words: rewritePhrase(data, montage, phrase, draft) });
    setDraft(null);
  };
  const rel = Math.max(0, phrase.start - montage.trim.start);
  return (
    <li className="ed-phrase" data-current={current || undefined}>
      <button type="button" className="ed-phrase-time" onClick={() => onSeek(phrase.start)}
              title={t("seek")} aria-label={t("seekTo", { time: fmtTime(rel, locale) })}>
        {fmtTime(rel, locale)}{phrase.kind === "hook" && <span className="ed-phrase-hook">{t("hook")}</span>}
      </button>
      <input className="ed-phrase-text" value={draft ?? text} aria-label={t("text")}
             onChange={(e) => setDraft(e.target.value)} onBlur={commit}
             onKeyDown={(e) => {
               if (e.key === "Enter") { e.preventDefault(); commit(); (e.target as HTMLInputElement).blur(); }
               if (e.key === "Escape") { e.preventDefault(); setDraft(null); }
             }} />
      <button type="button" className="ed-phrase-hide" title={t("cutPhrase")} aria-label={t("cutPhrase")} onClick={onCut}>
        <ScissorsLineDashed aria-hidden="true" />
      </button>
      <button type="button" className="ed-phrase-hide" title={t("hide")} aria-label={t("hide")}
              onClick={() => dispatch({ type: "setWords", words: hidePhrase(montage, phrase) })}>
        <EyeOff aria-hidden="true" />
      </button>
    </li>
  );
}
