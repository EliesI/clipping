import { apiFetch, BACKEND } from "@/lib/api";

/** Avancement renvoyé par GET /me/progress (spec E3 §4.3). */
export type Step = "queued" | "download" | "transcribe" | "choose" | "crop" | "render" | "check" | "ready" | "dropped";
export type LotClip = { video_id: number; clip_id: number | null; n: number; step: Step; started_at: string | null; pct?: number };
export type Lot = { video_id: number; title: string | null; ready: number; total: number; eta_s: number; clips: LotClip[] };
export type SubStep = "viewer_clips" | "chat" | "audio" | "transcript" | "kills" | "brain";
export type Search = { video_id: number; title: string | null; elapsed_s: number; eta_s: number; pct: number;
  sub_step?: SubStep; sub_pct?: number };
export type Progress = { lots: Lot[]; searches: Search[] };

export const isIdle = (p: Progress | null) => !p || (p.lots.length === 0 && p.searches.length === 0);

export async function fetchProgress(): Promise<Progress | null> {
  try {
    const r = await apiFetch(`${BACKEND}/me/progress`);
    return r.ok ? await r.json() : null;
  } catch {
    return null;                                 // réseau : on réessaie au prochain tour
  }
}
