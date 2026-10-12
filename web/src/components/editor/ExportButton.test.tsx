import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";
import { RenderLimitError } from "@/lib/api";
import ExportButton from "./ExportButton";

afterEach(() => { cleanup(); vi.clearAllMocks(); });

const view = (start: () => Promise<void>, rendersLeft: number | null) => render(
  <NextIntlClientProvider locale="fr" messages={fr}>
    <ExportButton render={{ start, status: null, step: null }} blocked={null} rendersLeft={rendersLeft} />
  </NextIntlClientProvider>);

it("rendus restants : affichés à 3 ou moins, décomptés à chaque rendu lancé, bouton désactivé à la limite", async () => {
  const start = vi.fn(async () => {});
  view(start, 2);
  expect(screen.getByTestId("renders-left").textContent).toBe("2 rendus restants");
  fireEvent.click(screen.getByRole("button", { name: "Exporter" }));
  await waitFor(() => expect(screen.getByTestId("renders-left").textContent).toBe("1 rendu restant"));
  fireEvent.click(screen.getByRole("button", { name: "Exporter" }));
  await waitFor(() => expect(screen.getByTestId("renders-left").textContent).toBe("Limite des rendus atteinte"));
  expect((screen.getByRole("button", { name: "Exporter" }) as HTMLButtonElement).disabled).toBe(true);
  expect(start).toHaveBeenCalledTimes(2);
});

it("beaucoup de rendus restants ou sans limite : rien d'affiché", () => {
  view(vi.fn(), 8);
  expect(screen.queryByTestId("renders-left")).toBeNull();
  cleanup();
  view(vi.fn(), null);
  expect(screen.queryByTestId("renders-left")).toBeNull();
});

it("refus de l'API (409 render_limit) : message clair, bouton désactivé", async () => {
  view(vi.fn(async () => { throw new RenderLimitError(); }), 5);
  fireEvent.click(screen.getByRole("button", { name: "Exporter" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Limite atteinte : 10 nouveaux rendus au plus par clip.");
  expect((screen.getByRole("button", { name: "Exporter" }) as HTMLButtonElement).disabled).toBe(true);
});
