import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/i18n/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
  Link: ({ children, href }: { children: React.ReactNode; href: unknown }) => <a href={String(href)}>{children}</a>,
}));
const billing = vi.hoisted(() => ({ fetchBalance: vi.fn() }));
vi.mock("@/lib/billing", () => billing);
const pot = (total: number) => ({ monthly: total, pack: 0, total, quota: 30 });
const balance = (clips: number) => ({ unlimited: false, clips: pot(clips), minutes: pot(120) });

import MomentPicker from "./MomentPicker";
import type { MomentsPage } from "@/lib/videos";

afterEach(cleanup);
beforeEach(() => { billing.fetchBalance.mockResolvedValue(balance(22)); });

const PAGE: MomentsPage = {
  id: 7, state: "choosing", title: "Rediff CS2", url: null, duration_s: 3600, range_start_s: null, range_end_s: null,
  clip_credits: 1, kind: "gaming", game: { status: "unknown_game", name: "Counter-Strike" },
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

const MANY: MomentsPage = { ...PAGE, game: { status: "ok", name: "H1Z1" }, moments: [1, 2, 3].map((id) => ({
  ...PAGE.moments[0], id, start_s: id * 100, title: `Moment ${id}`, prechecked: true, potential: 90 - id })) };

it("total en clips : « 3 clips — il t'en restera 19 »", async () => {
  view(MANY);
  const total = screen.getByTestId("moments-total");
  await waitFor(() => expect(total.textContent).toBe("3 clips — il t'en restera 19"));
  expect((screen.getByRole("button", { name: "Créer les clips" }) as HTMLButtonElement).disabled).toBe(false);
});

it("solde de clips trop bas : pré-cochés ramenés au solde, manque signalé, lien vers les packs", async () => {
  billing.fetchBalance.mockResolvedValue(balance(2));
  view(MANY);
  const total = screen.getByTestId("moments-total");
  await waitFor(() => expect(total.textContent).toBe("2 clips — il t'en restera 0"));
  fireEvent.click(screen.getByRole("button", { name: "Tout cocher" }));
  expect(total.textContent).toContain("Il te manque 1 clip.");
  expect(screen.getByRole("link", { name: "Acheter un pack de clips" })).toBeTruthy();
  expect((screen.getByRole("button", { name: "Créer les clips" }) as HTMLButtonElement).disabled).toBe(true);
});
