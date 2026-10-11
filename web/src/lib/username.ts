import { z } from "zod";
import { BACKEND } from "./api";

/** Mêmes règles que l'API (clipfactory/usernames.py) : 3–24 caractères [a-z0-9_], pas de « _ » au début, à la fin ni
 *  doublé. La liste réservée reste côté API (réponse « reserved » de la vérification de disponibilité, 422). */
export const USERNAME_RE = /^[a-z0-9](?:[a-z0-9_]{1,22})[a-z0-9]$/;
export const isUsername = (s: string) => USERNAME_RE.test(s) && !s.includes("__");

/** Saisie du pseudo : minuscules, sans le « @ » tapé par habitude ni espaces. */
export const cleanUsernameInput = (s: string) => s.toLowerCase().replace(/^@+/, "").replace(/\s+/g, "");

/** Nettoie la saisie en place en gardant le curseur à sa position (au lieu de le renvoyer en fin de champ). */
export function applyCleanUsername(el: HTMLInputElement): void {
  const raw = el.value;
  const cleaned = cleanUsernameInput(raw);
  if (cleaned === raw) return;
  const pos = el.selectionStart;
  el.value = cleaned;
  if (pos !== null) el.setSelectionRange(cleanUsernameInput(raw.slice(0, pos)).length, cleanUsernameInput(raw.slice(0, pos)).length);
}

export const usernameSchema = z.string().trim().toLowerCase().refine(isUsername, "usernameInvalid");

// caractères de contrôle, de format et séparateurs de ligne/paragraphe, refusés par l'API
const CONTROL = /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u;
export const DISPLAY_NAME_MAX = 50;
export const displayNameSchema = z.string().trim()
  .max(DISPLAY_NAME_MAX, "displayNameTooLong")
  .refine((s) => !CONTROL.test(s), "displayNameInvalid");

export type Availability = "checking" | "available" | "taken" | "invalid" | "reserved";

/** GET /auth/username-available ; null si l'API ne répond pas (pas de message affiché). */
export async function fetchAvailability(username: string, signal?: AbortSignal): Promise<Exclude<Availability, "checking"> | null> {
  try {
    const r = await fetch(`${BACKEND}/auth/username-available?username=${encodeURIComponent(username)}`, { signal });
    if (!r.ok) return null;
    const { available, reason } = (await r.json()) as { available: boolean; reason: string | null };
    if (available) return "available";
    return reason === "taken" || reason === "reserved" ? reason : "invalid";
  } catch {
    return null;
  }
}

export interface Identity { email: string; username: string; display_name: string | null; affiliate?: boolean }

/** Nom montré à l'utilisateur : nom affiché, sinon @pseudo. */
export const shownName = (u: Pick<Identity, "username" | "display_name">) => u.display_name || `@${u.username}`;

/** Initiales de l'avatar : « Jean Dupont » → « JD », « Elies » → « EL » ; sans nom affiché, depuis le pseudo
 *  (« jean_dupont » → « JD », « elieshariate » → « EL »). */
export function initials(u: Pick<Identity, "username" | "display_name">): string {
  const source = u.display_name?.trim() || u.username;
  const parts = source.split(u.display_name?.trim() ? /\s+/ : /_+/).filter(Boolean);
  const chars = parts.length >= 2 ? [Array.from(parts[0])[0], Array.from(parts[1])[0]] : Array.from(source).slice(0, 2);
  return chars.join("").toUpperCase();
}
