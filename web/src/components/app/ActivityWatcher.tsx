"use client";
import { useEffect, useRef } from "react";
import { useRouter } from "@/i18n/navigation";
import { apiFetch, BACKEND } from "@/lib/api";

const FAST_MS = 20_000, SLOW_MS = 60_000, SLOW_AFTER_MS = 10 * 60_000, STOP_AFTER_MS = 60 * 60_000;

/** Monté seulement quand un traitement est en cours : interroge /me/activity (deux comptages légers), onglet visible
 *  seulement, toutes les 20 s puis 60 s après 10 min, arrêt après 1 h ; la page n'est recalculée que si un clip ou une
 *  recherche vient d'aboutir. */
export default function ActivityWatcher() {
  const router = useRouter();
  const ready = useRef<number | null>(null);
  useEffect(() => {
    const t0 = Date.now();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    async function tick() {
      if (stopped || Date.now() - t0 > STOP_AFTER_MS) return;
      if (document.visibilityState === "visible") {
        try {
          const r = await apiFetch(`${BACKEND}/me/activity`);
          if (r.ok) {
            const a: { busy: number; ready: number } = await r.json();
            if (ready.current !== null && a.ready !== ready.current) router.refresh();
            ready.current = a.ready;
            if (a.busy === 0) { router.refresh(); return; }       // plus rien en cours : dernière mise à jour
          }
        } catch { /* réseau : on réessaie au prochain tour */ }
      }
      timer = setTimeout(tick, Date.now() - t0 > SLOW_AFTER_MS ? SLOW_MS : FAST_MS);
    }
    timer = setTimeout(tick, FAST_MS);
    return () => { stopped = true; clearTimeout(timer); };
  }, [router]);
  return null;
}
