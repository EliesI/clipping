import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import Logo from "./Logo";

afterEach(cleanup);

it("affiche le pictogramme et le nom", () => {
  render(<Logo name="ClipFactory" />);
  expect(screen.getByText("ClipFactory").className).toContain("font-heading");
});

it("compact : pictogramme seul avec aria-label", () => {
  render(<Logo name="ClipFactory" compact />);
  expect(screen.getByLabelText("ClipFactory")).toBeTruthy();
  expect(screen.queryByText("ClipFactory")).toBeNull();
});
