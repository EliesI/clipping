"use client";
// Onglet « Sous-titres » : les sous-titres phrase par phrase, comme le rendu les découpe. Réécrire une phrase retouche ses
// mots (validé en quittant le champ ou par Entrée, Échap annule) ; clic sur l'heure : la tête de lecture y va.
import { useState, type Dispatch } from "react";
import { EyeOff } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import type { HistoryAction } from "@/lib/montage";
import { fmtTime } from "@/lib/panels";
import { hidePhrase, phraseText, rewritePhrase } from "@/lib/phrases";
import type { EditorData, Montage, Phrase } from "@/lib/types";

interface Props { data: EditorData; montage: Montage; phrases: Phrase[] | null; time: number;
  dispatch: Dispatch<HistoryAction>; onSeek: (t: number) => void; }

export default function PhrasesPanel({ data, montage, phrases, time, dispatch, onSeek }: Props) {
  const t = useTranslations("editor.phrases");
  if (phrases === null) return <p className="muted">{t("loading")}</p>;
  const subsOff = phrases.length === 0;
  return (
    <>
      <p className="muted">{t(subsOff ? "empty" : "help")}</p>
      <ol className="ed-phrases">
        {phrases.map((p) => (
          <PhraseRow key={`${p.words[0]}-${p.words.length}`} data={data} montage={montage} phrase={p}
                     current={time >= p.start && time < p.end + 0.2} dispatch={dispatch} onSeek={onSeek} />
        ))}
      </ol>
    </>
  );
}

function PhraseRow({ data, montage, phrase, current, dispatch, onSeek }: { data: EditorData; montage: Montage;
  phrase: Phrase; current: boolean; dispatch: Dispatch<HistoryAction>; onSeek: (t: number) => void }) {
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
      <button type="button" className="ed-phrase-hide" title={t("hide")} aria-label={t("hide")}
              onClick={() => dispatch({ type: "setWords", words: hidePhrase(montage, phrase) })}>
        <EyeOff aria-hidden="true" />
      </button>
    </li>
  );
}
