import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";
import DemoClip from "./DemoClip";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const view = () => render(
  <NextIntlClientProvider locale="fr" messages={fr}><DemoClip id={12} title="Le pari" /></NextIntlClientProvider>);

function reduceMotion(reduce: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: reduce && query === "(prefers-reduced-motion: reduce)", media: query,
    addEventListener() {}, removeEventListener() {},
  }));
}

it("lecture muette en boucle, son au clic", () => {
  reduceMotion(false);
  view();
  const video = screen.getByLabelText("Le pari") as HTMLVideoElement;
  expect(video.getAttribute("src")).toBe("/backend/landing/clips/12/video");
  expect(video.muted).toBe(true);
  expect(video.loop && video.autoplay && video.playsInline).toBe(true);
  expect(screen.queryByRole("button", { name: "Lire" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Activer le son" }));
  expect(video.muted).toBe(false);
  expect(screen.getByRole("button", { name: "Couper le son" })).toBeTruthy();
});

it("mouvement réduit : pas de lecture automatique, bouton Lire", () => {
  reduceMotion(true);
  view();
  const video = screen.getByLabelText("Le pari") as HTMLVideoElement;
  expect(video.autoplay).toBe(false);
  const play = vi.fn().mockResolvedValue(undefined);
  video.play = play;
  fireEvent.click(screen.getByRole("button", { name: "Lire" }));
  expect(play).toHaveBeenCalled();
});
