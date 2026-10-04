"use client";
import { useEffect, useState } from "react";
import { fetchProgress, type Search } from "@/lib/progress";
import SearchProgress from "./SearchProgress";

const POLL_MS = 10_000;

/** Attente de la recherche des moments d'une vidéo : temps restant tiré de /me/progress (onglet visible). La page
 *  de choix se recharge d'elle-même quand la recherche aboutit. */
export default function SearchWait({ videoId, fallback }: { videoId: number; fallback: React.ReactNode }) {
  const [search, setSearch] = useState<Search | null>(null);
  useEffect(() => {
    let stopped = false;
    async function load() {
      if (document.visibilityState !== "visible") return;
      const p = await fetchProgress();
      if (!stopped && p) setSearch(p.searches.find((s) => s.video_id === videoId) ?? null);
    }
    void load();
    const id = setInterval(load, POLL_MS);
    return () => { stopped = true; clearInterval(id); };
  }, [videoId]);
  return search ? <SearchProgress search={search} /> : <>{fallback}</>;
}
