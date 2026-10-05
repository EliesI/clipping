"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { renderStatus, startAnalyze, startRender } from "./api";
import { msg, type Msg } from "./msg";
import type { RenderStatus } from "./types";

const STEPS = new Set(["analyze", "render", "qa"]);

/** Étape affichée d'un rendu : la tâche en cours, l'erreur de la tâche en échec, ou « Terminé » avec le lien.
 * Le contrôle qualité d'un clip monté n'est qu'informatif : son échec (remonté en avertissement) ne masque pas le rendu.
 * L'erreur d'une tâche (texte du moteur, en français) est reprise telle quelle, comme la validation (spec §4.5). */
export function nextRenderStep(s: RenderStatus): { label: Msg; done: boolean; failed: Msg | null } {
  const failed = s.tasks.find((t) => t.state === "failed" && (t.kind !== "qa" || !s.render_url));
  if (failed) return { label: msg("editor.render.step.failed"), done: true,
    failed: failed.error ? msg("editor.render.failedDetail", { detail: failed.error }) : msg("editor.render.failedUnknown") };
  const open = s.tasks.some((t) => t.state !== "done" && t.state !== "failed");
  if (s.render_url && !open) return { label: msg("editor.render.step.done"), done: true, failed: null };
  // analyse seule terminée (aucun rendu demandé)
  if (!open && s.tasks.length > 0 && s.tasks.every((t) => t.kind === "analyze"))
    return { label: msg("editor.render.step.analyzed"), done: true, failed: null };
  const current = s.tasks.find((t) => t.state !== "done") ?? s.tasks[s.tasks.length - 1];
  return { label: msg(`editor.render.step.${current && STEPS.has(current.kind) ? current.kind : "waiting"}`), done: false, failed: null };
}

/** Lance le rendu du montage enregistré et suit ses tâches toutes les 1,5 s jusqu'à la fin ou l'échec.
 * `onAnalyzed` : appelé une fois quand un rendu qui a analysé de nouvelles bornes est terminé (le plan a changé). */
export function useRender(clipId: number, onAnalyzed?: () => void) {
  const [status, setStatus] = useState<RenderStatus | null>(null);
  const since = useRef<number | null>(null);
  const notified = useRef(false);
  const start = useCallback(async (mode: "render" | "analyze" = "render") => {
    const t = await (mode === "analyze" ? startAnalyze : startRender)(clipId);
    since.current = t.id;
    notified.current = false;
    setStatus({ tasks: [{ id: t.id, kind: mode, state: "pending", error: null }], render_url: null, warnings: [], qa_score: null });
  }, [clipId]);
  useEffect(() => {
    if (since.current === null || !status || nextRenderStep(status).done) return;
    const from = since.current;
    let alive = true;
    const timer = setTimeout(async () => {
      try {
        const next = await renderStatus(clipId, from);
        if (alive) setStatus(next);
      } catch {
        // coupure passagère : on réessaie au prochain tour avec le même état
        if (alive) setStatus((s) => (s ? { ...s } : s));
      }
    }, 1500);
    return () => { alive = false; clearTimeout(timer); };
  }, [status, clipId]);
  useEffect(() => {
    if (!status || notified.current) return;
    const step = nextRenderStep(status);
    if (step.done && !step.failed && status.tasks.some((t) => t.kind === "analyze")) {
      notified.current = true;
      onAnalyzed?.();
    }
  }, [status, onAnalyzed]);
  return { start, status, step: status ? nextRenderStep(status) : null };
}
