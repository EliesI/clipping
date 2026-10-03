import { afterEach, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";
import AppearanceForm from "./AppearanceForm";

afterEach(() => { cleanup(); document.cookie = "theme=; path=/; max-age=0"; document.documentElement.classList.remove("dark"); });

it("applique le thème choisi (cookie et classe)", () => {
  render(<NextIntlClientProvider locale="fr" messages={fr}><AppearanceForm initial="system" /></NextIntlClientProvider>);
  expect(screen.getByRole("radio", { name: "Système" }).getAttribute("aria-checked")).toBe("true");
  fireEvent.click(screen.getByRole("radio", { name: "Sombre" }));
  expect(document.cookie).toContain("theme=dark");
  expect(document.documentElement.classList.contains("dark")).toBe(true);
});
