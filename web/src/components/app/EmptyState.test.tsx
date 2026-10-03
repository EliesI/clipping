import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { Film } from "lucide-react";
import EmptyState from "./EmptyState";

afterEach(cleanup);

it("affiche titre, texte et action", () => {
  render(<EmptyState icon={Film} title="Rien ici" description="Bientôt" action={<button>Agir</button>} />);
  expect(screen.getByRole("heading", { name: "Rien ici" })).toBeTruthy();
  expect(screen.getByText("Bientôt")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Agir" })).toBeTruthy();
});

it("sans action : pas de bouton", () => {
  render(<EmptyState icon={Film} title="Rien ici" description="Bientôt" />);
  expect(screen.queryByRole("button")).toBeNull();
});
