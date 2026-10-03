import { afterEach, expect, it, vi } from "vitest";

const session = vi.hoisted(() => ({
  apiGet: vi.fn(async (path: string) => ({ status: 200, data: path === "/billing/balance"
    ? { monthly: 120, pack: 30, total: 150, unlimited: false } : [] })),
  sessionUser: vi.fn(async () => null as null | { username: string; display_name: string | null }),
}));
vi.mock("@/lib/session", () => session);
vi.mock("next-intl/server", () => ({
  setRequestLocale: vi.fn(),
  getTranslations: vi.fn(async () => (k: string, v?: { name?: string }) => (k === "greeting" ? `Bonjour ${v?.name}` : k)),
}));
vi.mock("@/i18n/navigation", () => ({ Link: () => null }));
vi.mock("@/components/app/RecentClipsTable", () => ({ default: () => null }));
vi.mock("@/components/app/video/AddVideoButton", () => ({ default: () => null }));

import PageHeader from "@/components/app/PageHeader";
import Dashboard from "./page";

afterEach(() => vi.clearAllMocks());

/** Titre passé à PageHeader dans l'arbre rendu. */
function title(node: unknown): string | null {
  if (!node || typeof node !== "object") return null;
  if (Array.isArray(node)) return node.map(title).find(Boolean) ?? null;
  const el = node as { type?: unknown; props?: { children?: unknown; title?: string } };
  if (el.type === PageHeader) return el.props?.title ?? null;
  return title(el.props?.children);
}

const render = () => Dashboard({ params: Promise.resolve({ locale: "fr" }) });

it.each([
  [{ username: "elies", display_name: "Elies H." }, "Bonjour Elies H."],
  [{ username: "elies", display_name: null }, "Bonjour @elies"],
])("accueil : %j → « %s »", async (user, expected) => {
  session.sessionUser.mockResolvedValueOnce(user);
  expect(title(await render())).toBe(expected);
});

it("carte Crédits : solde réel (mois et packs)", async () => {
  const tree = JSON.stringify(await render(), (_k, v) => (typeof v === "function" ? undefined : v));
  expect(tree).toContain('"value":"150"');
  expect(tree).toContain('"badge":"creditsMonthly"');
});
