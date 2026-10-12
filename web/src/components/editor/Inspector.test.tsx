import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";
import type { EditorData, Montage, Overlay } from "@/lib/types";
import Inspector from "./Inspector";

afterEach(cleanup);

const data = { video: { width: 1920, height: 1080 } } as unknown as EditorData;
const montage = (overlays: Overlay[]) => ({ trim: { start: 100, end: 110 }, framing: [], words: {}, title: {},
  style: { template: "classic", overrides: {} }, bands: [], broll: [], music: [], cuts: [], overlays, voice_volume: 1,
  hook_keyword: null }) as Montage;

function setup(o: Overlay) {
  const edit = vi.fn();
  render(<NextIntlClientProvider locale="fr" messages={fr} timeZone="Europe/Paris">
    <Inspector data={data} montage={montage([o])} selected={{ track: "overlays", id: "0", ids: ["0"] }} assets={[]}
               dispatch={vi.fn()} edit={edit} onSelect={vi.fn()} />
  </NextIntlClientProvider>);
  return edit;
}

it("incrustation : champ « Fondu (s) » de 0 à 3 par pas de 0,1", () => {
  const edit = setup({ start: 100, end: 105, src: [0, 0, 0.5, 0.5], dst: [0, 0, 400, 300] });
  const field = screen.getByLabelText("Fondu (s)") as HTMLInputElement;
  expect([field.value, field.min, field.max, field.step]).toEqual(["0", "0", "3", "0.1"]);
  fireEvent.change(field, { target: { value: "0.8" } });
  expect(edit).toHaveBeenLastCalledWith("overlay0.fade", { type: "updateItem", key: "overlays", index: 0, patch: { fade: 0.8 } });
  fireEvent.change(field, { target: { value: "9" } });
  expect(edit).toHaveBeenLastCalledWith("overlay0.fade", { type: "updateItem", key: "overlays", index: 0, patch: { fade: 3 } });
  expect(screen.getByRole("heading", { name: "Incrustation" })).toBeTruthy();
});

it("incrustation d'image : titre et nom du fichier", () => {
  setup({ start: 100, end: 105, dst: [800, 40, 240, 120], asset: "logo.png", fade: 0.5 });
  expect(screen.getByRole("heading", { name: "Incrustation d'image" })).toBeTruthy();
  expect(screen.getByText("Image : logo.png")).toBeTruthy();
  expect((screen.getByLabelText("Fondu (s)") as HTMLInputElement).value).toBe("0.5");
});
