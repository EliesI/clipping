import { afterEach, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import EditorLink, { editorHref } from "./EditorLink";

afterEach(cleanup);

it("adresse localisée de l'éditeur", () => {
  expect(editorHref(13, "fr")).toBe("/fr/app/clips/13/edit");
  expect(editorHref("7", "en")).toBe("/en/app/clips/7/edit");
});

it("balise <a> simple (chargement complet, en-têtes COEP/COOP), pas un Link de next", () => {
  render(<EditorLink clipId={13} locale="en" className="x">Modifier</EditorLink>);
  const a = screen.getByRole("link", { name: "Modifier" });
  expect(a.tagName).toBe("A");
  expect(a.getAttribute("href")).toBe("/en/app/clips/13/edit");
  expect(a.className).toBe("x");
  // un Link de next annulerait le clic (preventDefault) pour naviguer côté client : ici le navigateur charge la page
  expect(fireEvent.click(a)).toBe(true);
});
