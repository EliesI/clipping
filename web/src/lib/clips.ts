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

const FINAL_STATES = new Set(["done", "failed", "no_clips", "duplicate"]);

export type GroupClip = CardClip & { at_s: number | null };
/** Une vidéo d'origine et tous ses clips (passages de l'écran de choix regroupés). */
export interface ClipGroup {
  id: number; title: string | null; channel: string | null; duration_s: number | null; created_at: string;
  clips: GroupClip[];  // clips rendus (et, pour le filtre « en cours », ceux en préparation), triés par minutage
  preparing: number;   // passages ou clips pas encore rendus (suivis par la carte d'avancement)
  empty: number;       // passages terminés sans clip
}

/** Regroupe les vidéos par vidéo d'origine : une section par rediff au lieu d'une par passage. Les sections suivent
 *  l'ordre reçu (les plus récentes d'abord) ; avec un filtre, seules restent celles qui ont un clip de cet état. */
export function groupByOrigin(videos: MeVideo[], filter: ClipFilter): ClipGroup[] {
  const byId = new Map(videos.map((v) => [v.id, v]));
  const hasKids = new Set(videos.filter((v) => v.parent_id !== null).map((v) => v.parent_id));
  const groups = new Map<number, ClipGroup>();
  for (const v of videos) {
    const head = v.parent_id ?? v.id;
    let g = groups.get(head);
    if (!g) {
      const origin = byId.get(head) ?? v;
      g = { id: head, title: origin.title, channel: origin.channel, duration_s: origin.duration_s,
            created_at: origin.created_at, clips: [], preparing: 0, empty: 0 };
      groups.set(head, g);
    }
    if (v.parent_id === null && hasKids.has(v.id)) continue;      // vidéo d'origine : ses clips sont dans les passages
    const final = FINAL_STATES.has(v.state);
    if (v.clips.length === 0) {
      if (final) g.empty += 1;
      else g.preparing += 1;
      continue;
    }
    for (const c of v.clips) {
      const shown = c.has_render || filter === "rendering";
      if (!shown) { g.preparing += 1; continue; }
      if (filter === "all" || c.status === filter) g.clips.push({ ...c, at_s: v.at_s ?? null });
    }
  }
  const out = [...groups.values()];
  for (const g of out) g.clips.sort((a, b) => (a.at_s ?? 0) - (b.at_s ?? 0) || a.id - b.id);
  return filter === "all" ? out.filter((g) => g.clips.length + g.preparing + g.empty > 0)
    : out.filter((g) => g.clips.length > 0);
}

/** Heure courante (ms), lue par la page serveur pour plier les sections anciennes. */
export const nowMs = () => Date.now();
