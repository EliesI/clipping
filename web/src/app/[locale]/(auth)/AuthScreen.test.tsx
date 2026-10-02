import { afterEach, expect, it, vi } from "vitest";

const session = vi.hoisted(() => ({
  getUser: vi.fn(async () => null as null | { id: number }),
}));
const redirect = vi.hoisted(() => vi.fn((url: string) => { throw new Error(`redirect ${url}`); }));
vi.mock("@/lib/session", () => session);
vi.mock("next/navigation", () => ({ redirect }));
vi.mock("next-intl/server", () => ({
  setRequestLocale: vi.fn(),
  getTranslations: vi.fn(async () => (k: string) => k),
}));
vi.mock("@/i18n/navigation", () => ({ Link: () => null }));
vi.mock("@/components/app/AuthForm", () => ({ default: () => null }));
vi.mock("@/components/app/LocaleSwitcher", () => ({ default: () => null }));

import AuthForm from "@/components/app/AuthForm";
import LocaleSwitcher from "@/components/app/LocaleSwitcher";
import AuthScreen from "./AuthScreen";

afterEach(() => vi.clearAllMocks());

/** Props passées à AuthForm dans l'arbre rendu par AuthScreen. */
function authFormProps(node: unknown): { mode: string; suite: string } | null {
  if (!node || typeof node !== "object") return null;
  if (Array.isArray(node)) return node.map(authFormProps).find(Boolean) ?? null;
  const el = node as { type?: unknown; props?: { children?: unknown } };
  if (el.type === AuthForm) return el.props as { mode: string; suite: string };
  return authFormProps(el.props?.children);
}

const render = (locale: string, suite?: string | string[], mode: "login" | "signup" = "login") =>
  AuthScreen({ mode, params: Promise.resolve({ locale }), searchParams: Promise.resolve({ suite }) });

it.each([
  ["en", "/fr/app", "/en/app"],
  ["en", "/fr/app/clips/3?x=1", "/en/app/clips/3?x=1"],
  ["fr", "/en/app", "/fr/app"],
  ["en", "/app/clips/3", "/en/app/clips/3"],
  ["en", undefined, "/en/app"],
  ["fr", ["/app", "/x"], "/fr/app"],
  ["en", "//evil.com", "/en/app"],
])("page %s, suite %j → AuthForm navigue vers %s (langue choisie = langue de la page)", async (locale, suite, expected) => {
  for (const mode of ["login", "signup"] as const) {
    expect(authFormProps(await render(locale, suite, mode))).toEqual({ mode, suite: expected });
  }
});

it("déjà connecté : redirection vers la suite dans la langue de la page", async () => {
  session.getUser.mockResolvedValueOnce({ id: 1 });
  await expect(render("en", "/fr/app/clips/3")).rejects.toThrow("redirect /en/app/clips/3");
});

/** Types des éléments de l'arbre rendu. */
function types(node: unknown): unknown[] {
  if (!node || typeof node !== "object") return [];
  if (Array.isArray(node)) return node.flatMap(types);
  const el = node as { type?: unknown; props?: { children?: unknown } };
  return [el.type, ...types(el.props?.children)];
}

it("pas de sélecteur de langue sur les pages d'auth (détection automatique)", async () => {
  for (const mode of ["login", "signup"] as const) expect(types(await render("fr", undefined, mode))).not.toContain(LocaleSwitcher);
});
