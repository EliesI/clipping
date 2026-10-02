"use client";
// Barre de rendu : lance le rendu du montage enregistré, suit ses étapes, puis lit et propose le résultat.
import { useState } from "react";
import { BACKEND } from "@/lib/api";
import { useRender } from "@/lib/useRender";

/** `blocked` : raison pour laquelle le rendu n'est pas possible maintenant (null : il l'est) ;
 * `onAnalyzed` : rendu terminé après l'analyse de nouvelles bornes (données de l'éditeur à recharger). */
export default function RenderBar({ clipId, blocked, onAnalyzed }:
  { clipId: number; blocked: string | null; onAnalyzed?: () => void }) {
  const { start, status, step } = useRender(clipId, onAnalyzed);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const running = starting || (!!step && !step.done);
  const taskId = status?.tasks[0]?.id;

  const onClick = async () => {
    setError(null); setStarting(true);
    try { await start(); } catch (e) { setError((e as Error).message); } finally { setStarting(false); }
  };

  return (
    <section className="render-bar">
      <div className="render-head">
        <button type="button" className="primary" disabled={!!blocked || running} title={blocked ?? undefined} onClick={onClick}>
          Rendre
        </button>
        {step && <span className={step.failed ? "danger" : step.done ? "ok" : "muted"} role="status">{step.label}</span>}
        {!step && blocked && <span className="muted">{blocked}</span>}
      </div>
      {error && <p className="danger" role="alert">{error}</p>}
      {step?.failed && <p className="danger" role="alert">{step.failed}</p>}
      {status && status.warnings.length > 0 && (
        <ul className="warnings" aria-label="Avertissements du contrôle">
          {status.warnings.map((w) => <li key={w}>{w}</li>)}
        </ul>
      )}
      {status?.render_url && (
        <div className="render-result">
          {/* le paramètre v contourne le cache : l'adresse du rendu reste la même d'un rendu à l'autre */}
          <video src={`${BACKEND}${status.render_url}&v=${taskId}`} controls playsInline preload="metadata" />
          <a href={`${BACKEND}${status.render_url}`} download>Télécharger</a>
        </div>
      )}
    </section>
  );
}
