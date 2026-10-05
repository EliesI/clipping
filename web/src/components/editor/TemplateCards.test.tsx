import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";
import TemplateCards from "./TemplateCards";

afterEach(cleanup);
const templates = { classic: {}, minimal: {}, gaming: { layout: "camsplit" } };

it("survol, focus et clic sur une carte de modèle", () => {
  const onHover = vi.fn(), onPick = vi.fn();
  render(<NextIntlClientProvider locale="fr" messages={fr}>
    <TemplateCards templates={templates} current="classic" onHover={onHover} onPick={onPick} />
  </NextIntlClientProvider>);
  const gaming = screen.getByRole("radio", { name: /Gaming/ });
  fireEvent.mouseEnter(gaming);
  expect(onHover).toHaveBeenLastCalledWith("gaming");
  fireEvent.mouseLeave(gaming);
  expect(onHover).toHaveBeenLastCalledWith(null);
  fireEvent.focus(gaming);
  expect(onHover).toHaveBeenLastCalledWith("gaming");
  fireEvent.click(gaming);
  expect(onPick).toHaveBeenCalledWith("gaming");
  expect(screen.getByRole("radio", { name: /Classique/ }).getAttribute("aria-checked")).toBe("true");
  expect(screen.getByText(/webcam \+ jeu/i)).toBeTruthy();
});
