import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { Film } from "lucide-react";
import StatCard from "./StatCard";

afterEach(cleanup);

it("carte de chiffre (section-cards) : libellé, valeur en grand, badge et pied de carte", () => {
  const { container } = render(<StatCard label="Clips" value="42" badge="3 vidéos" footer="Tirés de toutes tes vidéos" icon={Film} />);
  expect(screen.getByText("Clips")).toBeTruthy();
  const value = screen.getByText("42");
  expect(value.className).toContain("tabular-nums");
  expect(value.className).toMatch(/text-3xl/);
  expect(screen.getByText("3 vidéos").closest('[data-slot="badge"]')).toBeTruthy();
  expect(screen.getByText("Tirés de toutes tes vidéos").className).toContain("text-ink-muted");
  expect(container.querySelector('[data-slot="card-footer"]')).toBeTruthy();
});

it("sans badge, pied ni icône", () => {
  const { container } = render(<StatCard label="Clips" value="42" />);
  expect(container.querySelector("svg")).toBeNull();
  expect(container.querySelector('[data-slot="badge"]')).toBeNull();
  expect(container.querySelector('[data-slot="card-footer"]')).toBeNull();
});
