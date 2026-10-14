import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";
import CaptionBox from "./CaptionBox";

let sent: unknown[] = [];
function api(status: number, body: unknown) {
  sent = [];
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
    sent.push(JSON.parse(String(init?.body)));
    return new Response(JSON.stringify(body), { status });
  }));
}
afterEach(() => { cleanup(); vi.unstubAllGlobals(); localStorage.clear(); });

const view = (onGenerated = vi.fn(), left = 30) => render(
  <NextIntlClientProvider locale="fr" messages={fr} timeZone="Europe/Paris">
    <CaptionBox clipId={7} description={null} left={left} onGenerated={onGenerated} />
  </NextIntlClientProvider>);

it("génère la description, affiche l'alerte et la transmet à la page", async () => {
  api(200, { description: "Il craque 😳\n\n#fyp", hashtags: ["#fyp"], warning: "Audio risqué.", captions_left: 29 });
  const onGenerated = vi.fn();
  view(onGenerated);
  fireEvent.click(screen.getByLabelText("Ajouter « clip fait avec Clipy »"));      // décochée
  fireEvent.click(screen.getByRole("button", { name: "Générer la description" }));
  expect(await screen.findByText(/Il craque 😳/)).toBeTruthy();
  expect(sent[0]).toEqual({ clipy: false });
  expect(screen.getByRole("alert").textContent).toContain("Audio risqué.");
  expect(screen.getByText("29 / 30 aujourd'hui")).toBeTruthy();
  expect(onGenerated).toHaveBeenCalledWith({ description: "Il craque 😳\n\n#fyp", hashtags: ["#fyp"] });
  expect(screen.getByRole("button", { name: "Régénérer" })).toBeTruthy();
  expect(localStorage.getItem("clipy.caption.mention")).toBe("0");
});

it("limite du jour atteinte : bouton coupé et message clair", async () => {
  api(429, { detail: { code: "caption_limit", message: "x" } });
  view(vi.fn(), 1);
  fireEvent.click(screen.getByRole("button", { name: "Générer la description" }));
  expect(await screen.findByText(/limite de 30 descriptions/)).toBeTruthy();
  await waitFor(() => expect((screen.getByRole("button", { name: "Générer la description" }) as HTMLButtonElement).disabled)
    .toBe(true));
});
