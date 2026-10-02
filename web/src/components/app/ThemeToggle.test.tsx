import { afterEach, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import ThemeToggle from "./ThemeToggle";

afterEach(() => { cleanup(); document.documentElement.className = ""; });
const labels = { light: "Clair", dark: "Sombre", system: "Système", trigger: "Thème" };

it("bascule en sombre", async () => {
  render(<ThemeToggle labels={labels} initial="light" />);
  fireEvent.pointerDown(screen.getByRole("button", { name: "Thème" }));
  fireEvent.click(await screen.findByRole("menuitemradio", { name: "Sombre" }));
  expect(document.documentElement.classList.contains("dark")).toBe(true);
});

it("coche le choix initial", async () => {
  render(<ThemeToggle labels={labels} initial="system" />);
  fireEvent.pointerDown(screen.getByRole("button", { name: "Thème" }));
  const item = await screen.findByRole("menuitemradio", { name: "Système" });
  expect(item.getAttribute("aria-checked")).toBe("true");
});
