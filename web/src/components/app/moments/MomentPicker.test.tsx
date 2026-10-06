import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/i18n/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
  Link: ({ children, href }: { children: React.ReactNode; href: unknown }) => <a href={String(href)}>{children}</a>,
}));
vi.mock("@/lib/billing", () => ({ fetchBalance: vi.fn(async () => ({ monthly: 120, pack: 0, total: 120, unlimited: false })) }));

import MomentPicker from "./MomentPicker";
import type { MomentsPage } from "@/lib/videos";

afterEach(cleanup);

const PAGE: MomentsPage = {
  id: 7, state: "choosing", title: "Rediff CS2", url: null, duration_s: 3600, range_start_s: null, range_end_s: null,
  clip_credits: 6, kind: "gaming", game: { status: "unknown_game", name: "Counter-Strike" },
  moments: [{ id: 1, start_s: 100, end_s: 130, score: 7.8, potential: 78, badges: ["emotion"], sensitive: false,
              title: "Rage au clutch", reason: "r", sources: [], prechecked: false }],
};
const view = (page: MomentsPage) => render(
  <NextIntlClientProvider locale="fr" messages={fr}><MomentPicker videoId={7} initial={page} /></NextIntlClientProvider>);

it("jeu sans lecture des kills : le client est prévenu et choisit de continuer ou non", async () => {
  view(PAGE);
  expect(screen.getByRole("alert").textContent).toContain("Counter-Strike : lecture des kills pas encore disponible");
  expect(screen.queryByText("Rage au clutch")).toBeNull();
  expect(screen.getByRole("link", { name: "Ne pas créer de clips" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Voir les moments et continuer" }));
  expect(await screen.findByText("Rage au clutch")).toBeTruthy();
});

it("jeu reconnu : les moments s'affichent directement", async () => {
  view({ ...PAGE, game: { status: "ok", name: "H1Z1" } });
  expect(await screen.findByText("Rage au clutch")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});
