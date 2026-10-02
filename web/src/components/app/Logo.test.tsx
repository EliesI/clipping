import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { BRAND } from "@/config/brand";
import Logo from "./Logo";

afterEach(cleanup);

it("mot-logo : le nom de la marque dans la police de marque, sans pictogramme", () => {
  const { container } = render(<Logo />);
  const word = screen.getByText(BRAND.name);
  expect(word.className).toContain("font-brand");
  expect(container.querySelector("svg")).toBeNull();
});

it("taille réglable", () => {
  render(<Logo className="text-3xl" />);
  expect(screen.getByText(BRAND.name).className).toContain("text-3xl");
});

it("compact : la première lettre seule, nom complet pour les lecteurs d'écran", () => {
  render(<Logo compact />);
  const mark = screen.getByRole("img", { name: BRAND.name });
  expect(mark.textContent).toBe(BRAND.name[0]);
  expect(mark.className).toContain("font-brand");
  expect(screen.queryByText(BRAND.name)).toBeNull();
});
