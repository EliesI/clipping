"use client";
import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { useRouter } from "@/i18n/navigation";
import { fetchProgress, isIdle, type Progress } from "@/lib/progress";
import LotProgress from "./LotProgress";

const FAST_MS = 10_000, SLOW_MS = 30_000, SLOW_AFTER_MS = 10 * 60_000, STOP_AFTER_MS = 60 * 60_000;

/** Lots en cours de « Mes clips » : interroge /me/progress (onglet visible seulement) toutes les 10 s, 30 s après
 *  10 min, arrêt après 1 h ; la page n'est recalculée que si un clip devient prêt ou qu'un lot se termine. */
export default function ProgressWatcher({ initial }: { initial: Progress }) {
  const t = useTranslations("progress");
  const router = useRouter();
  const [progress, setProgress] = useState<Progress>(initial);
  const last = useRef(signature(initial));
  useEffect(() => {
    const t0 = Date.now();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    async function tick() {
      if (stopped || Date.now() - t0 > STOP_AFTER_MS) return;
      if (document.visibilityState === "visible") {
        const p = await fetchProgress();
        if (p) {
          setProgress(p);
          const sig = signature(p);
          if (sig !== last.current) router.refresh();        // clip prêt, lot ou recherche terminés
          last.current = sig;
          if (isIdle(p)) return;
        }
      }
      timer = setTimeout(tick, Date.now() - t0 > SLOW_AFTER_MS ? SLOW_MS : FAST_MS);
    }
    timer = setTimeout(tick, FAST_MS);
    return () => { stopped = true; clearTimeout(timer); };
  }, [router]);
  if (progress.lots.length === 0) return null;
  return (
    <section aria-labelledby="progress-title" className="flex flex-col gap-3">
      <h2 id="progress-title" className="font-heading text-base font-semibold text-ink">{t("title")}</h2>
      {progress.lots.map((lot) => <LotProgress key={lot.video_id} lot={lot} />)}
    </section>
  );
}

/** Ce qui doit recalculer la page : lots et recherches présents, et nombre de clips prêts de chacun. */
function signature(p: Progress): string {
  return [...p.lots.map((l) => `${l.video_id}:${l.ready}`), ...p.searches.map((s) => `s${s.video_id}`)].join(",");
}
