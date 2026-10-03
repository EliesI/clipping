import type { CardClip, ClipStatus, MeVideo } from "./backoffice";

export const CLIP_FILTERS = ["all", "to_review", "ready", "rendering", "failed"] as const;
export type ClipFilter = (typeof CLIP_FILTERS)[number];

/** Valeur de `?etat=` : inconnue ou absente → « all ». */
export function parseFilter(v: string | string[] | undefined): ClipFilter {
  return CLIP_FILTERS.find((f) => f === v) ?? "all";
}

/** Vidéos qui ont au moins un clip de l'état, avec ces clips seulement ; « all » : inchangé. */
export function filterClips(videos: MeVideo[], status: ClipStatus | "all"): MeVideo[] {
  if (status === "all") return videos;
  return videos
    .map((v) => ({ ...v, clips: v.clips.filter((c) => c.status === status) }))
    .filter((v) => v.clips.length > 0);
}

/** Les n clips aux id les plus grands (les plus récents). */
export function recentClips(videos: MeVideo[], n: number): CardClip[] {
  return videos.flatMap((v) => v.clips).sort((a, b) => b.id - a.id).slice(0, n);
}

export function summary(videos: MeVideo[]): { total: number; ready: number } {
  const all = videos.flatMap((v) => v.clips);
  return { total: all.length, ready: all.filter((c) => c.status === "ready").length };
}

/** Nombre de clips par filtre (pour les compteurs des filtres). */
export function countByFilter(videos: MeVideo[]): Record<ClipFilter, number> {
  const all = videos.flatMap((v) => v.clips);
  return Object.fromEntries(CLIP_FILTERS.map((f) => [f, f === "all" ? all.length : all.filter((c) => c.status === f).length])) as Record<ClipFilter, number>;
}
