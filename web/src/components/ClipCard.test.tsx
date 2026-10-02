import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import ClipCard from "./ClipCard";
import { formatDuration } from "@/lib/backoffice";

afterEach(cleanup);
const clip = { id: 4, title: "Le pari", duration: 75, status: "ready" as const, edited: true, has_render: true };

it("affiche titre, durée, état, badge et lien vers le détail", () => {
  render(<ClipCard clip={clip} />);
  expect(screen.getByRole("link").getAttribute("href")).toBe("/app/clips/4");
  expect(screen.getByText("Le pari")).toBeTruthy();
  expect(screen.getByText("1:15")).toBeTruthy();
  expect(screen.getByText("Prêt")).toBeTruthy();
  expect(screen.getByText("retouché")).toBeTruthy();
  expect(screen.getByTestId("thumb").getAttribute("style")).toContain("/backend/clips/4/thumb.jpg");
});

it("sans rendu : pas de miniature ni de badge", () => {
  render(<ClipCard clip={{ ...clip, has_render: false, edited: false }} />);
  expect(screen.getByTestId("thumb").getAttribute("style") ?? "").not.toContain("thumb.jpg");
  expect(screen.queryByText("retouché")).toBeNull();
});

it("formatDuration", () => {
  expect([formatDuration(75), formatDuration(3725), formatDuration(9), formatDuration(null)])
    .toEqual(["1:15", "1:02:05", "0:09", ""]);
});
