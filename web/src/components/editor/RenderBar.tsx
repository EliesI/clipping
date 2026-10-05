"use client";
// Barre de rendu : lance le rendu du montage enregistré, suit ses étapes, puis lit et propose le résultat.
import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { BACKEND } from "@/lib/api";
import type { Msg } from "@/lib/msg";
import { apiErrorMsg } from "@/lib/panels";
import { useRender } from "@/lib/useRender";
import { useMsg } from "./useMsg";

/** `blocked` : raison pour laquelle le rendu n'est pas possible maintenant (null : il l'est) ;
 * `onAnalyzed` : rendu terminé après l'analyse de nouvelles bornes (données de l'éditeur à recharger). */
export default function RenderBar({ clipId, blocked, onAnalyzed, onRunning, needsAnalysis }:
  { clipId: number; blocked: Msg | null; onAnalyzed?: () => void; onRunning?: (running: boolean) => void;
    /** L'aperçu attend une analyse (nouvelles bornes, personne à suivre) : bouton « Analyser ». */
    needsAnalysis?: boolean }) {
  const t = useTranslations("editor.render");
  const tm = useMsg();
  const { start, status, step } = useRender(clipId, onAnalyzed);
  const [error, setError] = useState<Msg | null>(null);
  const [starting, setStarting] = useState(false);
  const running = starting || (!!step && !step.done);
  // l'éditeur désactive « Version originale » pendant un rendu
  useEffect(() => { onRunning?.(running); }, [running, onRunning]);
  const taskId = status?.tasks[0]?.id;
  const blockedText = blocked ? tm(blocked) : undefined;

  const run = async (mode: "render" | "analyze") => {
    setError(null); setStarting(true);
    try { await start(mode); } catch (e) { setError(apiErrorMsg(e)); } finally { setStarting(false); }
  };

  return (
    <section className="render-bar">
      <div className="render-head">
        <Button type="button" disabled={!!blocked || running} title={blockedText} onClick={() => { void run("render"); }}>{t("button")}</Button>
        {needsAnalysis && (
          <Button type="button" variant="outline" disabled={!!blocked || running} title={t("analyzeHint")}
                  onClick={() => { void run("analyze"); }}>{t("analyze")}</Button>
        )}
        {step && <span className={step.failed ? "danger" : step.done ? "ok" : "muted"} role="status">{tm(step.label)}</span>}
        {!step && blockedText && <span className="muted">{blockedText}</span>}
      </div>
      {error && <p className="danger" role="alert">{tm(error)}</p>}
      {step?.failed && <p className="danger" role="alert">{tm(step.failed)}</p>}
      {/* avertissements du contrôle qualité : texte du moteur, en français (comme la validation, spec §4.5) */}
      {status && status.warnings.length > 0 && (
        <ul className="warnings" aria-label={t("warnings")}>
          {status.warnings.map((w) => <li key={w}>{w}</li>)}
        </ul>
      )}
      {status?.render_url && (
        <div className="render-result">
          {/* le paramètre v contourne le cache : l'adresse du rendu reste la même d'un rendu à l'autre */}
          <video src={`${BACKEND}${status.render_url}&v=${taskId}`} controls playsInline preload="metadata" />
          <Button asChild variant="outline" size="sm">
            <a href={`${BACKEND}${status.render_url}&download=1`} download><Download aria-hidden="true" />{t("download")}</a>
          </Button>
        </div>
      )}
    </section>
  );
}
