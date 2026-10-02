import { afterEach, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import DemoClip from "./DemoClip";

afterEach(cleanup);

it("lecture muette en boucle, son au clic", () => {
  render(<DemoClip id={12} title="Le pari" />);
  const video = screen.getByLabelText("Le pari") as HTMLVideoElement;
  expect(video.getAttribute("src")).toBe("/backend/landing/clips/12/video");
  expect(video.muted).toBe(true);
  expect(video.loop && video.autoplay && video.playsInline).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Activer le son" }));
  expect(video.muted).toBe(false);
  expect(screen.getByRole("button", { name: "Couper le son" })).toBeTruthy();
});
