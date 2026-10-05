"use client";
// Onglet « Montage » : bornes du clip et passages coupés. Retirer les blancs ou les « euh » en un clic, couper une
// phrase de la transcription (montage par le texte), revoir et rétablir chaque passage coupé.
import type { Dispatch } from "react";
import { RotateCcw, ScissorsLineDashed } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { fillerCuts, keptDuration, mergeCuts, silenceCuts } from "@/lib/cuts";
import type { HistoryAction } from "@/lib/montage";
import { fmtTime } from "@/lib/panels";
import { phraseText } from "@/lib/phrases";
import type { Cut, EditorData, Montage, Phrase } from "@/lib/types";
import { Num, type Edit } from "./fields";

interface Props { data: EditorData; montage: Montage; phrases: Phrase[] | null; time: number;
  dispatch: Dispatch<HistoryAction>; edit: Edit; onSeek: (t: number) => void; }

/** Texte des mots (retouchés) qui tombent dans un passage coupé. */
function cutText(data: EditorData, m: Montage, c: Cut): string {
  return data.words.map((w, i) => {
    const e = m.words[String(data.word_offset + i)] ?? {};
    const s = e.start ?? w.s, en = e.end ?? w.e;
    return (s + en) / 2 >= c.start && (s + en) / 2 < c.end ? (e.text ?? w.w).trim() : "";
  }).filter(Boolean).join(" ");
}

export default function MontagePanel({ data, montage: m, phrases, time, dispatch, edit, onSeek }: Props) {
  const t = useTranslations("editor.montage");
  const locale = useLocale();
  const rel = (s: number) => fmtTime(Math.max(0, s - m.trim.start), locale);
  // ajoute des passages coupés en une annulation ; jamais moins de 5 s de clip
  const cut = (spans: Cut[]) => {
    const cuts = mergeCuts(m, spans);
    if (!spans.length || JSON.stringify(cuts) === JSON.stringify(m.cuts)) { toast.info(t("nothingToCut")); return; }
    if (keptDuration({ trim: m.trim, cuts }) < 5) { toast.error(t("tooShort")); return; }
    dispatch({ type: "setList", key: "cuts", items: cuts });
  };
  const removed = m.trim.end - m.trim.start - keptDuration(m);
  // transcription et passages coupés, dans l'ordre du clip
  const rows = [
    ...(phrases ?? []).map((p) => ({ kind: "phrase" as const, start: p.start, p })),
    ...m.cuts.map((c, i) => ({ kind: "cut" as const, start: c.start, c, i })),
  ].sort((a, b) => a.start - b.start);

  return (
    <>
      <h3>{t("bounds")}</h3>
      <div className="ed-bounds">
        <Num label={t("start")} value={m.trim.start} step={0.01}
             onChange={(v) => edit("trim.start", { type: "setTrim", start: v, end: m.trim.end })} />
        <Num label={t("end")} value={m.trim.end} step={0.01}
             onChange={(v) => edit("trim.end", { type: "setTrim", start: m.trim.start, end: v })} />
      </div>
      <p className="muted">{t("duration", { duration: fmtTime(keptDuration(m), locale) })}</p>

      <h3>{t("cuts")}</h3>
      <div className="ed-cut-tools">
        <Button type="button" variant="outline" size="sm" title={t("silencesHint")}
                onClick={() => cut(silenceCuts(data, m))}>{t("silences")}</Button>
        <Button type="button" variant="outline" size="sm" title={t("fillersHint")}
                onClick={() => cut(fillerCuts(data, m))}>{t("fillers")}</Button>
      </div>
      {m.cuts.length > 0 && (
        <p className="ed-cut-summary">
          {t("cutSummary", { n: m.cuts.length, duration: fmtTime(removed, locale) })}
          <Button type="button" variant="ghost" size="sm" onClick={() => dispatch({ type: "setList", key: "cuts", items: [] })}>
            {t("restoreAll")}
          </Button>
        </p>
      )}
      <p className="muted">{t("help")}</p>
      {phrases === null ? <p className="muted">{t("loading")}</p> : (
        <ol className="ed-phrases">
          {rows.map((r) => r.kind === "phrase" ? (
            <li key={`p${r.p.words[0]}`} className="ed-phrase" data-current={time >= r.p.start && time < r.p.end + 0.2 || undefined}>
              <button type="button" className="ed-phrase-time" onClick={() => onSeek(r.p.start)}>{rel(r.p.start)}</button>
              <span className="ed-phrase-read">{phraseText(data, m, r.p)}</span>
              <button type="button" className="ed-phrase-hide" title={t("cutPhrase")} aria-label={t("cutPhrase")}
                      onClick={() => cut([{ start: r.p.start, end: r.p.end }])}>
                <ScissorsLineDashed aria-hidden="true" />
              </button>
            </li>
          ) : (
            <li key={`c${r.i}`} className="ed-phrase ed-phrase-cut">
              <button type="button" className="ed-phrase-time" onClick={() => onSeek(r.c.start)}>{rel(r.c.start)}</button>
              <span className="ed-phrase-read">
                {cutText(data, m, r.c) || t("cutSilence")} <small>({fmtTime(r.c.end - r.c.start, locale)})</small>
              </span>
              <button type="button" className="ed-phrase-hide" title={t("restore")} aria-label={t("restore")}
                      onClick={() => dispatch({ type: "setList", key: "cuts", items: m.cuts.filter((_, j) => j !== r.i) })}>
                <RotateCcw aria-hidden="true" />
              </button>
            </li>
          ))}
        </ol>
      )}
    </>
  );
}
