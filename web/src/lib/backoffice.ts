export type ClipStatus = "rendering" | "failed" | "ready" | "to_review";
export interface CardClip {
  id: number; title: string; duration: number; status: ClipStatus; edited: boolean; has_render: boolean;
  potential?: number;   // potentiel du moment (0–100)
  thumb_v?: number | null;   // version de la miniature (date du rendu) : adresse stable, gardée en cache
}

/** Adresse de la miniature d'un clip rendu : versionnée, le navigateur la garde jusqu'au rendu suivant. */
export function thumbUrl(backend: string, clip: CardClip): string {
  return `${backend}/clips/${clip.id}/thumb.jpg${clip.thumb_v ? `?v=${clip.thumb_v}` : ""}`;
}
export interface MeVideo {
  id: number; title: string | null; channel: string | null; duration_s: number | null; created_at: string;
  state: string; parent_id: number | null; at_s?: number | null; clips: CardClip[];
}
export interface MeClip extends CardClip {
  video: { id: number; title: string | null };
  render_url: string | null; expired: boolean; qa_score: number | null; hook: string;
  /** Potentiel (0–100), type de la vidéo, critères forts ; contrôles qualité ratés (voyants « à revoir »). */
  potential: number; kind: string | null; badges: string[]; qa_issues: string[];
  metadata: Record<string, { title: string | null; description: string; hashtags: string[] }>;
  /** Descriptions TikTok que Claude peut encore écrire aujourd'hui pour ce compte. */
  captions_left?: number;
}
export const STATUS_LABEL: Record<ClipStatus, string> = {
  rendering: "Rendu en cours", failed: "Échec", ready: "Prêt", to_review: "À revoir",
};
export const PLATFORM_LABEL: Record<string, string> = { tiktok: "TikTok", youtube: "Shorts", instagram: "Reels" };
/** 75 → « 1:15 » ; 3725 → « 1:02:05 ». */
export function formatDuration(s: number | null): string {
  if (s == null) return "";
  const t = Math.round(s), h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), sec = t % 60;
  const mm = h ? String(m).padStart(2, "0") : String(m);
  return `${h ? `${h}:` : ""}${mm}:${String(sec).padStart(2, "0")}`;
}
