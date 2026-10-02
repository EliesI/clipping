import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import PageHeader from "./PageHeader";

afterEach(cleanup);

it("affiche titre h1, description et actions", () => {
  render(<PageHeader title="Mes clips" description="Tout est là" actions={<button>Ajouter</button>} />);
  expect(screen.getByRole("heading", { level: 1, name: "Mes clips" })).toBeTruthy();
  expect(screen.getByText("Tout est là")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Ajouter" })).toBeTruthy();
});
