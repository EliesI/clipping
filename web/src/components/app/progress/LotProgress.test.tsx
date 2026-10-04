import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";
import LotProgress from "./LotProgress";
import SearchProgress from "./SearchProgress";
import type { Lot } from "@/lib/progress";

afterEach(cleanup);
const wrapper = ({ children }: { children: React.ReactNode }) =>
  <NextIntlClientProvider locale="fr" messages={fr}>{children}</NextIntlClientProvider>;
const lot: Lot = {
  video_id: 6, title: "Rocket League", ready: 3, total: 10, eta_s: 240,
  clips: [
    { video_id: 7, clip_id: 1, n: 1, step: "ready", started_at: null },
    { video_id: 8, clip_id: 2, n: 2, step: "render", started_at: null },
    { video_id: 9, clip_id: null, n: 3, step: "queued", started_at: null },
  ],
};

it("carte d'un lot : résumé, temps restant, barre et une ligne par clip", () => {
  render(<LotProgress lot={lot} />, { wrapper });
  expect(screen.getByText("Rocket League")).toBeTruthy();
  expect(screen.getByText(/3 clips prêts sur 10/)).toBeTruthy();
  expect(screen.getByText(/≈ 4 min restantes/)).toBeTruthy();
  expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("30");
  expect(screen.getByText("Rendu…")).toBeTruthy();
  expect(screen.getByText("En file d'attente")).toBeTruthy();
  expect(screen.getAllByRole("listitem")).toHaveLength(3);
});

it("moins d'une minute", () => {
  render(<LotProgress lot={{ ...lot, eta_s: 40 }} />, { wrapper });
  expect(screen.getByText(/moins d'une minute/)).toBeTruthy();
});

it("recherche des moments : temps restant et barre", () => {
  render(<SearchProgress search={{ video_id: 6, title: "x", elapsed_s: 60, eta_s: 130, pct: 38 }} />, { wrapper });
  expect(screen.getByText("Recherche des moments…")).toBeTruthy();
  expect(screen.getByText(/≈ 3 min restantes/)).toBeTruthy();
  expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("38");
});

it("pourcentage réel de l'étape et sous-étape de la recherche", () => {
  const withPct: Lot = { ...lot, clips: [{ ...lot.clips[1], pct: 45 }] };
  render(<LotProgress lot={withPct} />, { wrapper });
  expect(screen.getByText("Rendu… 45 %")).toBeTruthy();
  cleanup();
  render(<SearchProgress search={{ video_id: 6, title: "x", elapsed_s: 60, eta_s: 130, pct: 38, sub_step: "audio", sub_pct: 62 }} />, { wrapper });
  expect(screen.getByText("Écoute du son… 62 %")).toBeTruthy();
});
