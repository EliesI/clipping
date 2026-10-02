import { afterEach, expect, it, vi } from "vitest";

const session = vi.hoisted(() => ({
  requireUser: vi.fn<(path: string, locale: string) => Promise<{ id: number; email: string; locale: string }>>(
    async (path) => { throw new Error(`redirection vers la connexion (${path})`); }),
  getLanding: vi.fn(async () => ({ product_name: "ClipFactory", plans: [], demo: [] })),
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

it("avec session : cadre avec l'e-mail, le nom du produit, le thème et la barre repliée du cookie", async () => {
  session.requireUser.mockResolvedValueOnce({ id: 1, email: "moi@ex.fr", locale: "fr" });
  hdrs.cookies = { theme: "dark", sidebar: "collapsed" };
  const el = (await AppLayout({ children: "contenu", params: params("fr") })) as unknown as { props: Record<string, unknown> };
  expect(el.props).toMatchObject({ email: "moi@ex.fr", productName: "ClipFactory", theme: "dark", initialCollapsed: true,
    children: "contenu" });
});

it("cookie de thème inconnu : système ; barre dépliée par défaut", async () => {
  session.requireUser.mockResolvedValueOnce({ id: 1, email: "moi@ex.fr", locale: "fr" });
  hdrs.cookies = { theme: "rose" };
  const el = (await AppLayout({ children: null, params: params("fr") })) as unknown as { props: Record<string, unknown> };
  expect(el.props).toMatchObject({ theme: "system", initialCollapsed: false });
});
