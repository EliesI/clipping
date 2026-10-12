import { afterEach, expect, it, vi } from "vitest";

const BALANCE = vi.hoisted(() => ({ unlimited: false, clips: { monthly: 5, pack: 0, total: 5, quota: 30 },
  minutes: { monthly: 60, pack: 0, total: 60, quota: 240 } }));
const session = vi.hoisted(() => ({
  requireUser: vi.fn<(path: string, locale: string) => Promise<{ id: number; email: string; locale: string; username: string; display_name: string | null; email_verified: boolean; notify_clips_ready: boolean }>>(
    async (path) => { throw new Error(`redirection vers la connexion (${path})`); }),
  getBalance: vi.fn(async () => BALANCE as typeof BALANCE | null),
}));
const hdrs = vi.hoisted(() => ({ pathname: null as string | null, cookies: {} as Record<string, string> }));
vi.mock("@/lib/session", () => session);
vi.mock("next/headers", () => ({
  headers: async () => new Headers(hdrs.pathname ? { "x-pathname": hdrs.pathname } : {}),
  cookies: async () => ({ get: (k: string) => (k in hdrs.cookies ? { value: hdrs.cookies[k] } : undefined) }),
}));
vi.mock("next-intl/server", () => ({ setRequestLocale: () => undefined }));
// AppShell est un module client : seul son composant par défaut est importable côté serveur (pas de constantes)
vi.mock("@/components/app/AppShell", () => ({ default: (p: object) => p }));

import AppLayout from "./layout";

afterEach(() => { vi.clearAllMocks(); hdrs.pathname = null; hdrs.cookies = {}; });

const params = (locale: string) => Promise.resolve({ locale });

it("sans session : la garde redirige en gardant l'adresse demandée (langue et query)", async () => {
  hdrs.pathname = "/en/app/clips?etat=ready";
  await expect(AppLayout({ children: null, params: params("en") })).rejects.toThrow("/en/app/clips?etat=ready");
  expect(session.requireUser).toHaveBeenCalledWith("/en/app/clips?etat=ready", "en");
});

it("sans x-pathname : retour à l'accueil du backoffice de la langue", async () => {
  await expect(AppLayout({ children: null, params: params("fr") })).rejects.toThrow();
  expect(session.requireUser).toHaveBeenCalledWith("/fr/app", "fr");
});

it("avec session : cadre avec le compte (e-mail, pseudo, nom affiché), le thème et la barre repliée du cookie sidebar_state (shadcn)", async () => {
  session.requireUser.mockResolvedValueOnce({ id: 1, email: "moi@ex.fr", locale: "fr", username: "moi", display_name: null, email_verified: true, notify_clips_ready: true });
  hdrs.cookies = { theme: "dark", sidebar_state: "false" };
  const el = (await AppLayout({ children: "contenu", params: params("fr") })) as unknown as { props: Record<string, unknown> };
  expect(el.props).toMatchObject({ user: { email: "moi@ex.fr", username: "moi", display_name: null, email_verified: true, notify_clips_ready: true }, theme: "dark", defaultOpen: false, children: "contenu",
    balance: BALANCE });
  expect(el.props).not.toHaveProperty("productName");
});

it("cookie sidebar_state=true : barre dépliée ; l'ancien cookie « sidebar » est ignoré", async () => {
  session.requireUser.mockResolvedValueOnce({ id: 1, email: "moi@ex.fr", locale: "fr", username: "moi", display_name: null, email_verified: true, notify_clips_ready: true })
    .mockResolvedValueOnce({ id: 1, email: "moi@ex.fr", locale: "fr", username: "moi", display_name: null, email_verified: true, notify_clips_ready: true });
  hdrs.cookies = { sidebar_state: "true" };
  let el = (await AppLayout({ children: null, params: params("fr") })) as unknown as { props: Record<string, unknown> };
  expect(el.props).toMatchObject({ defaultOpen: true });
  hdrs.cookies = { sidebar: "collapsed" };
  el = (await AppLayout({ children: null, params: params("fr") })) as unknown as { props: Record<string, unknown> };
  expect(el.props).toMatchObject({ defaultOpen: true });
});

it("cookie de thème inconnu : système ; barre dépliée par défaut", async () => {
  session.requireUser.mockResolvedValueOnce({ id: 1, email: "moi@ex.fr", locale: "fr", username: "moi", display_name: null, email_verified: true, notify_clips_ready: true });
  hdrs.cookies = { theme: "rose" };
  const el = (await AppLayout({ children: null, params: params("fr") })) as unknown as { props: Record<string, unknown> };
  expect(el.props).toMatchObject({ theme: "system", defaultOpen: true });
});

it("adresse non confirmée : l'e-mail est transmis au bandeau, sinon null", async () => {
  const u = { id: 1, email: "moi@ex.fr", locale: "fr", username: "moi", display_name: null, notify_clips_ready: true };
  session.requireUser.mockResolvedValueOnce({ ...u, email_verified: false }).mockResolvedValueOnce({ ...u, email_verified: true });
  let el = (await AppLayout({ children: null, params: params("fr") })) as unknown as { props: Record<string, unknown> };
  expect(el.props.unverifiedEmail).toBe("moi@ex.fr");
  el = (await AppLayout({ children: null, params: params("fr") })) as unknown as { props: Record<string, unknown> };
  expect(el.props.unverifiedEmail).toBeNull();
});
