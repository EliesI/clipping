import { apiFetch, BACKEND } from "./api";

/** Une version des notes de version (config/changelog.yaml), dans la langue demandée. */
export interface Release { version: string; date: string; title: string; items: string[] }
/** Notes de version du compte : la plus récente en premier ; `unseen` : à montrer en fenêtre sur le tableau de bord. */
export interface ChangelogPage { releases: Release[]; unseen: boolean }

/** Dernière version vue : la fenêtre ne revient plus. Sans effet en cas d'échec (elle reviendra au prochain passage). */
export async function markSeen(version: string): Promise<void> {
  try {
    await apiFetch(`${BACKEND}/me/changelog/seen`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version }),
    });
  } catch {
    /* réseau : sans conséquence */
  }
}
