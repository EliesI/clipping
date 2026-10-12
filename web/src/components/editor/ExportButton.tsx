"use client";
// « Exporter » dans l'en-tête de l'éditeur : lance le rendu du montage enregistré, affiche l'étape en cours, puis
// ouvre le résultat (lecture, téléchargement, avertissements du contrôle qualité) dans une fenêtre. Rendus limités par
// clip : le nombre restant s'affiche quand il en reste peu, le bouton se désactive à la limite.
import { useEffect, useState } from "react";
import { Download, Film, Loader2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { BACKEND, RenderLimitError } from "@/lib/api";
import type { Msg } from "@/lib/msg";
import { apiErrorMsg } from "@/lib/panels";
import type { useRender } from "@/lib/useRender";
import { useMsg } from "./useMsg";

/** Au plus ce nombre de rendus restants, le compteur s'affiche à côté du bouton. */
export const FEW_RENDERS = 3;

interface Props {
  render: ReturnType<typeof useRender>; blocked: Msg | null; onRunning?: (running: boolean) => void;
  /** Nouveaux rendus permis pour ce clip (API) ; null : sans limite. */
  rendersLeft?: number | null;
}

export default function ExportButton({ render, blocked, onRunning, rendersLeft = null }: Props) {
  const t = useTranslations("editor.render");
  const tq = useTranslations("scoring");
  const tm = useMsg();
  const { start, status, step } = render;
  const [error, setError] = useState<Msg | null>(null);
  const [starting, setStarting] = useState(false);
  // fenêtre du résultat : ouverte d'elle-même à la fin d'un rendu, jusqu'à ce qu'on la ferme
  const [closedFor, setClosedFor] = useState<number | undefined>(undefined);
  const [manual, setManual] = useState(false);
  // rendus lancés depuis la dernière lecture de l'API (remis à zéro quand elle renvoie un nouveau compte)
  const [base, setBase] = useState(rendersLeft);
  const [used, setUsed] = useState(0);
  const [limited, setLimited] = useState(false);
  if (base !== rendersLeft) { setBase(rendersLeft); setUsed(0); setLimited(false); }
  const left = limited ? 0 : rendersLeft === null ? null : Math.max(0, rendersLeft - used);
  const running = starting || (!!step && !step.done);
  useEffect(() => { onRunning?.(running); }, [running, onRunning]);
  // rendu terminé : le résultat s'ouvre de lui-même
  const url = status?.render_url ?? null;
  const taskId = status?.tasks[0]?.id;
  const open = manual || (!!url && !!step?.done && !step.failed && closedFor !== taskId);
  const setOpen = (o: boolean) => { setManual(o); if (!o) setClosedFor(taskId); };

  const go = async () => {
    setError(null); setStarting(true);
    try {
      await start("render");
      setUsed((u) => u + 1);
    } catch (e) {
      if (e instanceof RenderLimitError) setLimited(true);
      setError(apiErrorMsg(e));
    } finally { setStarting(false); }
  };
  const problem = error ?? step?.failed ?? null;

  return (
    <>
      {step && !step.done && (
        <span className="ed-export-step muted" role="status"><Loader2 className="animate-spin" aria-hidden="true" />{tm(step.label)}</span>
      )}
      {/* limite des rendus : message en clair ; autre échec : « Échec », détail au survol */}
      {problem && <span className="ed-export-step danger" role="alert" title={tm(problem)}>{limited ? tm(problem) : t("step.failed")}</span>}
      {left !== null && left <= FEW_RENDERS && !problem && (
        <span className={left === 0 ? "ed-export-step danger" : "ed-export-step muted"} data-testid="renders-left">
          {left === 0 ? t("limitShort") : t("rendersLeft", { count: left })}
        </span>
      )}
      {url && !running && (
        <Button type="button" variant="outline" size="sm" onClick={() => setOpen(true)}><Film aria-hidden="true" />{t("result")}</Button>
      )}
      <Button type="button" size="sm" disabled={!!blocked || running || left === 0}
              title={left === 0 ? t("limitReached") : blocked ? tm(blocked) : t("exportHint")}
              onClick={() => { void go(); }}>
        {t("export")}
      </Button>
      <Dialog open={open && !!url} onOpenChange={setOpen}>
        <DialogContent className="ed-result-dialog" closeLabel={t("close")}>
          <DialogHeader>
            <DialogTitle>{t("result")}</DialogTitle>
            <DialogDescription>{problem ? tm(problem) : t("resultHelp")}</DialogDescription>
          </DialogHeader>
          {url && (
            <div className="render-result">
              {/* le paramètre v contourne le cache : l'adresse du rendu reste la même d'un rendu à l'autre */}
              {/* crossOrigin : l'éditeur exige CORS pour toute ressource d'un autre domaine (COEP require-corp) ; sans
                  lui, la vidéo du stockage est bloquée et reste noire */}
              <video src={`${BACKEND}${url}&v=${taskId}`} controls playsInline preload="metadata" crossOrigin="anonymous" />
              <Button asChild variant="outline" size="sm">
                <a href={`${BACKEND}${url}&download=1`} download><Download aria-hidden="true" />{t("download")}</a>
              </Button>
            </div>
          )}
          {status && status.warnings.length > 0 && (
            <ul className="warnings" aria-label={t("warnings")}>
              {status.warnings.map((w) => <li key={w}>{tq.has(`issues.${w}` as "issues.cut_end") ? tq(`issues.${w}` as "issues.cut_end") : w}</li>)}
            </ul>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}
