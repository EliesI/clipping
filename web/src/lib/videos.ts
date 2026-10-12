import { apiFetch, BACKEND } from "./api";
import type { Balance, Unit } from "./billing";

export const MAX_UPLOAD = 4 * 1024 ** 3;   // 4 Go, comme l'API
export const VIDEO_EXT = /\.(mp4|mov|mkv|webm)$/i;
export const MIN_RANGE_S = 10;

export interface Probe {
  url: string; title: string | null; channel: string | null; duration_s: number; thumbnail: string | null;
  profile: string; max_clip_s: number; kind?: VideoKind;
}
/** Type de vidéo : règle la notation des moments (clipfactory/scoring.py). */
export const KINDS = ["gaming", "discussion", "podcast", "vlog"] as const;
export type VideoKind = (typeof KINDS)[number];
export interface Uploaded { upload_id: string; filename: string; duration_s: number }
export interface Added {
  id: number; state: string; title: string | null; existing: boolean; credits_reserved: number; mode: "choose" | "direct";
}
/** Recherche des moments : minutes d'analyse débitées (minutes commencées de la plage), clips par moment choisi,
 *  minutes d'analyse disponibles (null : compte sans limite). */
/** Devis d'une vidéo longue : minutes d'analyse ; sans assez de minutes (`direct`), montée directe jusqu'à
 *  `direct_max_s`, `direct_clips` clips réservés (ceux qui ne sortent pas sont rendus). */
export interface Quote {
  minutes: number; clip_credits: number; left_minutes: number | null;
  direct?: boolean; direct_max_s?: number; direct_clips?: number;
}
export interface ProposedMoment {
  id: number; start_s: number; end_s: number; score: number; title: string; reason: string;
  sources: { detail: string }[]; prechecked: boolean;
  /** Potentiel (0–100), critères forts de la grille, sujet sensible (jamais pré-coché). */
  potential: number; badges: string[]; sensitive: boolean;
}
export interface MomentsPage {
  id: number; state: string; title: string | null; url: string | null; duration_s: number | null;
  range_start_s: number | null; range_end_s: number | null; clip_credits: number; moments: ProposedMoment[];
  kind: VideoKind | null;
  /** Vidéo gaming : lecture des kills (statut ok, unknown_game, no_player, error ; nom du jeu ou catégorie Twitch). */
  game?: { status: string | null; name: string | null } | null;
}
/** Clips débités par moment choisi ou par vidéo courte. */
export const CLIP_CREDITS = 1;
export const MAX_CLIP_S = 90;
export interface AddBody {
  url?: string; upload_id?: string; profile: string; start_s?: number; end_s?: number; kind?: VideoKind | "auto";
}

/** Moments pré-cochés, du plus fort au moins fort, jamais plus que le solde de clips ne paie (solde inconnu ou
 *  illimité : tous). */
export function prechecks(moments: ProposedMoment[], clipCredits: number,
  balance: Pick<Balance, "clips" | "unlimited"> | null): Set<number> {
  const picked = moments.filter((m) => m.prechecked).sort((a, b) => b.potential - a.potential);
  const room = balance && !balance.unlimited ? Math.floor(balance.clips.total / Math.max(1, clipCredits)) : picked.length;
  return new Set(picked.slice(0, Math.max(0, room)).map((m) => m.id));
}

/** Erreur d'ajout : `code` de l'API (bad_url, private, unavailable, playlist, no_duration, bad_format, too_big,
 *  unreadable, missing_parts, bad_range, too_many, insufficient_credits…) ou du site (upload_failed, generic).
 *  Solde insuffisant (402) : besoin, disponible et unité (minutes d'analyse pour une vidéo longue, clips sinon). */
export class AddVideoError extends Error {
  constructor(public code: string, public needed = 0, public available = 0, public unit: Unit = "clips") { super(code); }
}

async function fail(r: Response, fallback = "generic"): Promise<never> {
  let d: { code?: string; needed?: number; available?: number; unit?: Unit } | undefined;
  try {
    const body = await r.json();
    d = body?.detail && typeof body.detail === "object" && !Array.isArray(body.detail) ? body.detail : undefined;
  } catch {
    d = undefined;
  }
  throw new AddVideoError(d?.code ?? fallback, d?.needed ?? 0, d?.available ?? 0, d?.unit === "minutes" ? "minutes" : "clips");
}

const jsonInit = (body: unknown): RequestInit => ({
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

async function call<T>(path: string, init?: RequestInit, fallback?: string): Promise<T> {
  const r = await apiFetch(`${BACKEND}${path}`, init);
  if (!r.ok) await fail(r, fallback);
  return r.json();
}

export const probeUrl = (url: string) => call<Probe>("/me/videos/probe", jsonInit({ url }));
export const fetchProfiles = () => call<string[]>("/me/profiles");
export const addVideo = (body: AddBody) => call<Added>("/me/videos", jsonInit(body), "bad_range");
export const fetchQuote = (seconds: number) => call<Quote>(`/me/preanalysis/quote?seconds=${Math.ceil(seconds)}`);
export const fetchMoments = (videoId: number) => call<MomentsPage>(`/me/videos/${videoId}/moments`);
export const chooseMoments = (videoId: number, momentIds: number[], extra: { start_s: number; end_s: number }[]) =>
  call<{ created: number }>(`/me/videos/${videoId}/moments`, jsonInit({ moment_ids: momentIds, extra }));

async function putPart(path: string, chunk: Blob): Promise<Response> {
  for (let attempt = 1; ; attempt++) {
    try {
      return await apiFetch(path, { method: "PUT", body: chunk });
    } catch (e) {
      if (e instanceof Error && e.message === "session expirée") throw e;   // apiFetch renvoie vers la connexion
      if (attempt >= 2) throw new AddVideoError("upload_failed");
    }
  }
}

/** Envoie le fichier en parties (taille donnée par l'API) ; `onProgress` reçoit la part envoyée (0 → 1). */
export async function uploadFile(file: File, onProgress: (fraction: number) => void): Promise<Uploaded> {
  if (!VIDEO_EXT.test(file.name)) throw new AddVideoError("bad_format");
  if (file.size > MAX_UPLOAD) throw new AddVideoError("too_big");
  const up = await call<{ upload_id: string; part_size: number; parts: number }>(
    "/me/uploads", jsonInit({ filename: file.name, size: file.size }));
  onProgress(0);
  for (let n = 1; n <= up.parts; n++) {
    const chunk = file.slice((n - 1) * up.part_size, Math.min(file.size, n * up.part_size));
    const r = await putPart(`${BACKEND}/me/uploads/${up.upload_id}/parts/${n}`, chunk);
    if (!r.ok) await fail(r, "upload_failed");
    onProgress(n / up.parts);
  }
  return call<Uploaded>(`/me/uploads/${up.upload_id}/complete`, { method: "POST" });
}
