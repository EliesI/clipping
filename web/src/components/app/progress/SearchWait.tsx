"use client";
import { useEffect, useState } from "react";
import { fetchProgress, type Search } from "@/lib/progress";
import SearchProgress from "./SearchProgress";

const FAST_MS = 10_000, SLOW_MS = 30_000, SLOW_AFTER_MS = 10 * 60_000, STOP_AFTER_MS = 60 * 60_000;

/** Attente de la recherche des moments d'une vidéo : temps restant tiré de /me/progress, onglet visible seulement,
 *  toutes les 10 s puis 30 s après 10 min, arrêt après 1 h. La page de choix se recharge d'elle-même quand la
 *  recherche aboutit. */
export default function SearchWait({ videoId, fallback }: { videoId: number; fallback: React.ReactNode }) {
  const [search, setSearch] = useState<Search | null>(null);
  useEffect(() => {
    const t0 = Date.now();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    async function tick() {
      if (stopped || Date.now() - t0 > STOP_AFTER_MS) return;
      if (document.visibilityState === "visible") {
        const p = await fetchProgress();
        if (!stopped && p) setSearch(p.searches.find((s) => s.video_id === videoId) ?? null);
      }
      if (!stopped) timer = setTimeout(tick, Date.now() - t0 > SLOW_AFTER_MS ? SLOW_MS : FAST_MS);
    }
    timer = setTimeout(tick, 0);
    return () => { stopped = true; clearTimeout(timer); };
  }, [videoId]);
  return search ? <SearchProgress search={search} /> : <>{fallback}</>;
}
