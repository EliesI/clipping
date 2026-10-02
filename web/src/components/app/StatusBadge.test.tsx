import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import StatusBadge from "./StatusBadge";

afterEach(cleanup);

it.each([
  ["to_review", "bg-info", "text-info-ink"],
  ["ready", "bg-success", "text-success-ink"],
  ["rendering", "bg-warning", "text-warning-ink"],
  ["failed", "bg-danger", "text-danger-ink"],
] as const)("%s utilise la paire de tokens %s / %s", (status, bg, ink) => {
  render(<StatusBadge status={status} label="Libellé" />);
  const el = screen.getByText("Libellé");
  expect(el.className.split(" ")).toContain(bg);
  expect(el.className.split(" ")).toContain(ink);
});
