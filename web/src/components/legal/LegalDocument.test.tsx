import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import LegalDocument from "./LegalDocument";

afterEach(cleanup);

it("titres, paragraphes et hébergeurs", () => {
  render(<LegalDocument title="Mentions légales" updated="Version du 2026-10-03" sections={[
    { id: "editor", title: "Éditeur du site", paragraphs: ["Premier.", "Second."] },
    { id: "hosting", title: "Hébergement", paragraphs: ["Hébergé par :"],
      hosts: [{ id: "hostinger", nom: "Hostinger International Ltd", adresse: "Larnaca", site: "https://www.hostinger.fr",
                role: "Serveur" }] },
  ]} />);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Mentions légales");
  expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Éditeur du site", "Hébergement"]);
  expect(screen.getByText("Second.")).toBeTruthy();
  expect(screen.getByRole("link", { name: "www.hostinger.fr" }).getAttribute("href")).toBe("https://www.hostinger.fr");
  expect(screen.getByText("Larnaca")).toBeTruthy();
});
