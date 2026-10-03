/** « 1:02:03 », « 02:03 », « 75 » (secondes, décimales permises à la fin) → secondes ; null si invalide
 *  (minutes et secondes doivent rester sous 60 après le premier champ). */
export function parseTimecode(text: string): number | null {
  const t = text.trim();
  if (!/^\d+(:\d{1,2}){0,2}(\.\d+)?$/.test(t)) return null;
  const parts = t.split(":").map(Number);
  if (parts.slice(1).some((p) => p >= 60)) return null;
  return parts.reduce((acc, p) => acc * 60 + p, 0);
}

/** Secondes → « hh:mm:ss » (seconde inférieure). */
export function formatTimecode(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return [Math.floor(s / 3600), Math.floor((s % 3600) / 60), s % 60].map((n) => String(n).padStart(2, "0")).join(":");
}

/** Minutes commencées facturées pour une plage (au moins 1), comme `credits.minutes_for` de l'API. */
export function minutesFor(seconds: number): number {
  return Math.max(1, Math.ceil(Math.round(seconds * 1000) / 1000 / 60));
}
