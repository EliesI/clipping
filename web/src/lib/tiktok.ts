// Publication sur TikTok (spec 2026-10-13) : données de l'API, légende proposée, règles de l'écran de publication
// (celles de TikTok, redites par le serveur) et état affiché d'une publication.

export type Privacy = "PUBLIC_TO_EVERYONE" | "MUTUAL_FOLLOW_FRIENDS" | "FOLLOWER_OF_CREATOR" | "SELF_ONLY";
export const PRIVACY_ORDER: Privacy[] = ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY"];

export interface TikTokAccount { platform: "tiktok"; display_name: string; avatar: string | null; status: "ok" | "reconnect" }
/** `direct` : publication directe ouverte (app auditée par TikTok) ; sinon brouillon seulement. */
export interface AccountState { enabled: boolean; direct?: boolean; account: TikTokAccount | null }

export interface Creator {
  nickname: string; username: string; display_name: string; avatar: string | null;
  privacy_options: Privacy[]; comment_disabled: boolean; duet_disabled: boolean; stitch_disabled: boolean;
  max_duration_s: number;
}

export type PostState = "scheduled" | "sending" | "processing" | "published" | "inbox" | "failed" | "cancelled";
export interface Post {
  id: number; clip_id: number; mode: "direct" | "draft"; state: PostState; scheduled_at: string; scheduled: boolean;
  error: string | null; post_id: string | null; privacy: Privacy | null; caption: string; created_at: string | null;
  /** Brouillon : jeton de la page publique « copier la description » (TikTok n'accepte pas de légende en brouillon). */
  caption_token?: string | null;
}

export interface PostForm {
  mode: "direct" | "draft";
  caption: string;
  privacy: Privacy | null;
  allowComment: boolean; allowDuet: boolean; allowStitch: boolean;
  commercial: boolean; brandOrganic: boolean; brandContent: boolean;
  when: "now" | "later";
  /** Date locale saisie (`AAAA-MM-JJTHH:MM`, champ datetime-local). */
  at: string;
}

export const CAPTION_MAX = 2200;
export const MIN_DELAY_MS = 5 * 60_000;
export const MAX_DELAY_MS = 30 * 24 * 3600_000;

/** Longueur comptée par TikTok (unités UTF-16, comme `length` en JavaScript). */
export const captionLength = (text: string) => text.length;

/** Légende proposée : description TikTok du clip puis ses hashtags (sans doublon), sinon son titre. */
export function suggestCaption(meta: { title: string | null; description: string; hashtags: string[] } | undefined,
  fallback: string): string {
  if (!meta) return fallback;
  const base = (meta.description || meta.title || fallback).trim();
  const tags = meta.hashtags.map((h) => (h.startsWith("#") ? h : `#${h}`)).filter((h) => !base.includes(h));
  return [base, tags.join(" ")].filter(Boolean).join(" ").slice(0, CAPTION_MAX);
}

export const emptyForm = (caption: string): PostForm => ({
  mode: "direct", caption, privacy: null, allowComment: false, allowDuet: false, allowStitch: false,
  commercial: false, brandOrganic: false, brandContent: false, when: "now", at: "",
});

/** Champ datetime-local → date ; null si vide ou illisible. */
export function parseLocal(at: string): Date | null {
  if (!at) return null;
  const d = new Date(at);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** Valeur d'un champ datetime-local pour une date (heure locale). */
export function toLocalInput(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

export type Problem = "privacy" | "brandChoice" | "brandedPrivate" | "caption" | "schedule" | "duration";

/** Ce qui empêche l'envoi (vide : prêt). `direct` : publication directe ; sinon brouillon. */
export function problems(form: PostForm, creator: Creator, durationS: number, direct: boolean, now = Date.now()): Problem[] {
  const out: Problem[] = [];
  if (creator.max_duration_s && durationS > creator.max_duration_s + 0.5) out.push("duration");
  if (captionLength(form.caption) > CAPTION_MAX) out.push("caption");
  if (direct) {
    if (!form.privacy || !creator.privacy_options.includes(form.privacy)) out.push("privacy");
    if (form.commercial && !form.brandOrganic && !form.brandContent) out.push("brandChoice");
    if (form.commercial && form.brandContent && form.privacy === "SELF_ONLY") out.push("brandedPrivate");
  }
  if (form.when === "later") {
    const d = parseLocal(form.at);
    if (!d || d.getTime() < now + MIN_DELAY_MS - 60_000 || d.getTime() > now + MAX_DELAY_MS) out.push("schedule");
  }
  return out;
}

/** Corps de la requête de publication. */
export function payload(form: PostForm, direct: boolean) {
  const at = form.when === "later" ? parseLocal(form.at) : null;
  const commercial = direct && form.commercial;
  return {
    mode: direct ? "direct" : "draft", caption: form.caption,
    privacy: direct ? form.privacy : null,
    allow_comment: direct && form.allowComment, allow_duet: direct && form.allowDuet,
    allow_stitch: direct && form.allowStitch,
    brand_organic: commercial && form.brandOrganic, brand_content: commercial && form.brandContent,
    scheduled_at: at ? at.toISOString() : null,
  };
}

/** Texte d'accord de TikTok affiché sous les boutons (Music Usage, plus Branded Content si contenu de marque). */
export const consentKey = (form: PostForm): "consentMusic" | "consentBranded" =>
  form.commercial && form.brandContent ? "consentBranded" : "consentMusic";

/** Libellé de l'étiquette « contenu commercial » montrée à l'utilisateur, selon TikTok. */
export const commercialLabel = (form: PostForm): "labelPaid" | "labelPromotional" | null =>
  !form.commercial ? null : form.brandContent ? "labelPaid" : form.brandOrganic ? "labelPromotional" : null;

export const ACTIVE: PostState[] = ["scheduled", "sending", "processing"];

/** Publication en cours ou programmée (un seul à la fois par clip). */
export const activePost = (posts: Post[]) => posts.find((p) => ACTIVE.includes(p.state)) ?? null;
