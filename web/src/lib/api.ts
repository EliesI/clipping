import type { Locale } from "@/i18n/routing";
import { loginUrl } from "./nav";
import type { EditorData, Montage, RenderStatus } from "./types";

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

export class ConflictError extends Error {}
export class ValidationError extends Error {
  constructor(public messages: string[]) { super(messages.join(" ; ")); }
}

async function detail(r: Response): Promise<string[]> {
  try {
    const body = await r.json();
    const d = body.detail;
    return Array.isArray(d) ? d.map((x) => (typeof x === "string" ? x : x.msg ?? JSON.stringify(x))) : [String(d)];
  } catch {
    return [`erreur ${r.status}`];
  }
}

export async function fetchEditor(clipId: number): Promise<EditorData> {
  const r = await apiFetch(`${BACKEND}/clips/${clipId}/editor`);
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}

/** `keepalive` : la requête survit à la fermeture de la page (envoi au départ). */
export async function saveMontage(clipId: number, version: number, montage: Montage | null,
                                  keepalive = false): Promise<{ version: number }> {
  const r = await apiFetch(`${BACKEND}/clips/${clipId}/montage`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version, montage }),
    keepalive,
  });
  if (r.status === 409) throw new ConflictError((await detail(r)).join(" ; "));
  if (r.status === 422) throw new ValidationError(await detail(r));
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}

export interface PreviewSubs { ass: string; band: number; }

/** Piste ASS vide : l'aperçu sans sous-titres plutôt que des sous-titres faux. */
export const EMPTY_ASS = "[Script Info]\nScriptType: v4.00+\n";

/** ASS du rendu et hauteur du bandeau titre (0 : aucun) ; erreur avec un message court s'il ne peut être calculé. */
export async function previewAss(clipId: number, montage: Montage): Promise<PreviewSubs> {
  const r = await apiFetch(`${BACKEND}/clips/${clipId}/montage/preview.ass`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(montage),
  });
  if (r.status === 409) throw new Error("sous-titres disponibles après l'analyse des nouvelles bornes");
  if (!r.ok) throw new Error(`sous-titres indisponibles : ${(await detail(r)).join(" ; ")}`);
  return { ass: await r.text(), band: Number(r.headers.get("X-Title-Band") ?? 0) || 0 };
}

/** Tailles maximales des fichiers importés (comme l'API) ; le relais de Next.js est réglé juste au-dessus. */
export const MAX_AUDIO = 50 * 1024 * 1024, MAX_VISUAL = 200 * 1024 * 1024;
const AUDIO_EXT = /\.(mp3|wav|m4a|aac|ogg|flac)$/i;

export async function uploadAsset(clipId: number, file: File): Promise<{ name: string; kind: string; duration: number | null }> {
  // refusé avant l'envoi : au-delà de la limite du relais, l'API ne recevrait qu'un corps tronqué
  const audio = AUDIO_EXT.test(file.name);
  if (file.size > (audio ? MAX_AUDIO : MAX_VISUAL)) {
    throw new Error(`fichier trop gros : ${audio ? "50 Mo max pour la musique" : "200 Mo max pour le B-roll"}`);
  }
  const r = await apiFetch(`${BACKEND}/clips/${clipId}/assets/${encodeURIComponent(file.name)}`, { method: "PUT", body: file });
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}

export async function startRender(clipId: number): Promise<{ id: number }> {
  const r = await apiFetch(`${BACKEND}/clips/${clipId}/montage/render`, { method: "POST" });
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}

export async function renderStatus(clipId: number, since: number): Promise<RenderStatus> {
  const r = await apiFetch(`${BACKEND}/clips/${clipId}/montage/status?since=${since}`);
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}
