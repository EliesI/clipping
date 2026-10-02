import type { EditorData, Montage, RenderStatus } from "./types";

export const BACKEND = "/backend";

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
  const r = await fetch(`${BACKEND}/clips/${clipId}/editor`);
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}

export async function saveMontage(clipId: number, version: number, montage: Montage | null): Promise<{ version: number }> {
  const r = await fetch(`${BACKEND}/clips/${clipId}/montage`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version, montage }),
  });
  if (r.status === 409) throw new ConflictError((await detail(r)).join(" ; "));
  if (r.status === 422) throw new ValidationError(await detail(r));
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}

export interface PreviewSubs { ass: string; band: number; }

/** ASS du rendu et hauteur du bandeau titre (0 : aucun) ; null tant que les bornes ne sont pas analysées. */
export async function previewAss(clipId: number, montage: Montage): Promise<PreviewSubs | null> {
  const r = await fetch(`${BACKEND}/clips/${clipId}/montage/preview.ass`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(montage),
  });
  if (r.status === 409 || r.status === 422) return null;
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return { ass: await r.text(), band: Number(r.headers.get("X-Title-Band") ?? 0) || 0 };
}

export async function uploadAsset(clipId: number, file: File): Promise<{ name: string; kind: string; duration: number | null }> {
  const r = await fetch(`${BACKEND}/clips/${clipId}/assets/${encodeURIComponent(file.name)}`, { method: "PUT", body: file });
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}

export async function startRender(clipId: number): Promise<{ id: number }> {
  const r = await fetch(`${BACKEND}/clips/${clipId}/montage/render`, { method: "POST" });
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}

export async function renderStatus(clipId: number, since: number): Promise<RenderStatus> {
  const r = await fetch(`${BACKEND}/clips/${clipId}/montage/status?since=${since}`);
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}
