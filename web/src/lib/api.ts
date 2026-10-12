import type { Locale } from "@/i18n/routing";
import { loginUrl } from "./nav";
import type { Boxes } from "./stage";
import type { EditorData, Montage, Phrase, RenderStatus } from "./types";

export const BACKEND = "/backend";

/** Navigation hors de la page (objet séparé : remplaçable dans les tests, jsdom ne permet pas de changer location). */
export const navigation = { go: (url: string) => location.assign(url) };

/** Langue de la page courante : premier segment de l'adresse (`fr` par défaut). */
function currentLocale(): Locale {
  const first = location.pathname.split("/")[1];
  return first === "en" ? "en" : "fr";
}

/** fetch vers l'API ; session expirée (401) : retour à la connexion, puis à cette page. */
export async function apiFetch(input: string, init?: RequestInit): Promise<Response> {
  const r = await fetch(input, init);
  if (r.status === 401) {
    navigation.go(loginUrl(location.pathname + location.search, currentLocale()));
    throw new Error("session expirée");
  }
  return r;
}

/** Réponse en erreur de l'API : le site affiche son propre message selon le statut (`apiErrorMsg`) ; `messages`
 *  (texte de l'API, en français) n'est montré tel quel que pour la validation du montage (422, spec §4.5). */
export class ApiError extends Error {
  constructor(public status: number, public messages: string[]) { super(messages.join(" ; ")); }
}
export class ConflictError extends ApiError {
  constructor(messages: string[]) { super(409, messages); }
}
export class ValidationError extends ApiError {
  constructor(messages: string[]) { super(422, messages); }
}
/** Rendu refusé : le clip a atteint sa limite de nouveaux rendus depuis l'éditeur (409 `render_limit`). */
export class RenderLimitError extends ConflictError {
  constructor() { super(["render_limit"]); }
}
/** Fichier refusé avant l'envoi : au-delà de la taille permise pour son genre. */
export class TooBigError extends Error {
  constructor(public kind: "audio" | "visual") { super(`fichier trop gros (${kind})`); }
}

/** Champs refusés par une réponse 422 de FastAPI (`detail[].loc`, dernier élément : « username », « password »…). */
export async function invalidFields(r: Response): Promise<string[]> {
  try {
    const d = (await r.json())?.detail;
    return Array.isArray(d)
      ? d.flatMap((x) => (Array.isArray(x?.loc) && x.loc.length ? [String(x.loc[x.loc.length - 1])] : []))
      : [];
  } catch {
    return [];
  }
}

async function detail(r: Response): Promise<string[]> {
  try {
    const body = await r.json();
    const d = body.detail;
    return Array.isArray(d) ? d.map((x) => (typeof x === "string" ? x : x.msg ?? JSON.stringify(x))) : [String(d)];
  } catch {
    return [`HTTP ${r.status}`];
  }
}

async function fail(r: Response): Promise<never> {
  const messages = await detail(r);
  if (r.status === 409) throw new ConflictError(messages);
  if (r.status === 422) throw new ValidationError(messages);
  throw new ApiError(r.status, messages);
}

export async function fetchEditor(clipId: number): Promise<EditorData> {
  const r = await apiFetch(`${BACKEND}/clips/${clipId}/editor`);
  if (!r.ok) await fail(r);
  return r.json();
}

/** `keepalive` : la requête survit à la fermeture de la page (envoi au départ). */
export async function saveMontage(clipId: number, version: number, montage: Montage | null,
                                  keepalive = false): Promise<{ version: number }> {
  const r = await apiFetch(`${BACKEND}/clips/${clipId}/montage`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version, montage }),
    keepalive,
  });
  if (!r.ok) await fail(r);
  return r.json();
}

/** Sous-titres de l'aperçu : ASS du rendu, hauteur du bandeau titre (0 : aucun) et découpage en phrases. */
/** `boxes` : contours des éléments de l'ASS (titre, sous-titres, bandeaux), pour l'édition sur l'aperçu. */
export interface PreviewSubs { ass: string; band: number; phrases: Phrase[]; boxes: Boxes; }

/** Piste ASS vide : l'aperçu sans sous-titres plutôt que des sous-titres faux. */
export const EMPTY_ASS = "[Script Info]\nScriptType: v4.00+\n";

/** ASS du rendu, bandeau titre et phrases ; ApiError s'ils ne peuvent être calculés (409 : bornes pas encore
 *  analysées). */
export async function previewAss(clipId: number, montage: Montage, signal?: AbortSignal): Promise<PreviewSubs> {
  const r = await apiFetch(`${BACKEND}/clips/${clipId}/montage/preview`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(montage), signal,
  });
  if (!r.ok) await fail(r);
  const body = await r.json() as Partial<PreviewSubs>;
  return { ass: body.ass ?? EMPTY_ASS, band: Number(body.band) || 0, phrases: body.phrases ?? [], boxes: body.boxes ?? {} };
}

/** Tailles maximales des fichiers importés (comme l'API) ; le relais de Next.js est réglé juste au-dessus. */
export const MAX_AUDIO = 50 * 1024 * 1024, MAX_VISUAL = 200 * 1024 * 1024;
const AUDIO_EXT = /\.(mp3|wav|m4a|aac|ogg|flac)$/i;

/** Adresse d'un fichier importé du clip. */
export const assetUrl = (clipId: number, asset: string) => `${BACKEND}/clips/${clipId}/assets/${encodeURIComponent(asset)}`;

export async function uploadAsset(clipId: number, file: File): Promise<{ name: string; kind: string; duration: number | null }> {
  // refusé avant l'envoi : au-delà de la limite du relais, l'API ne recevrait qu'un corps tronqué
  const audio = AUDIO_EXT.test(file.name);
  if (file.size > (audio ? MAX_AUDIO : MAX_VISUAL)) throw new TooBigError(audio ? "audio" : "visual");
  const r = await apiFetch(`${BACKEND}/clips/${clipId}/assets/${encodeURIComponent(file.name)}`, { method: "PUT", body: file });
  if (!r.ok) await fail(r);
  return r.json();
}

export async function startRender(clipId: number): Promise<{ id: number }> {
  const r = await apiFetch(`${BACKEND}/clips/${clipId}/montage/render`, { method: "POST" });
  if (r.status === 409) {
    const code = await r.clone().json().then((b) => b?.detail?.code, () => undefined);
    if (code === "render_limit") throw new RenderLimitError();
  }
  if (!r.ok) await fail(r);
  return r.json();
}

/** Analyse seule (nouvelles bornes, personne à suivre) : l'aperçu se met à jour sans rendu. */
export async function startAnalyze(clipId: number): Promise<{ id: number }> {
  const r = await apiFetch(`${BACKEND}/clips/${clipId}/montage/analyze`, { method: "POST" });
  if (!r.ok) await fail(r);
  return r.json();
}

export async function renderStatus(clipId: number, since: number): Promise<RenderStatus> {
  const r = await apiFetch(`${BACKEND}/clips/${clipId}/montage/status?since=${since}`);
  if (!r.ok) await fail(r);
  return r.json();
}

/** Zone de webcam appliquée à toute la vidéo (prochains rendus de ses clips) : [x, y, w, h], [] ou null. */
export async function putVideoCam(videoId: number, box: number[] | null): Promise<void> {
  const r = await apiFetch(`${BACKEND}/me/videos/${videoId}/cam`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ box }),
  });
  if (!r.ok) await fail(r);
}
