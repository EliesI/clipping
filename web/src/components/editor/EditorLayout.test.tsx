import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";
import EditorLayout, { type PanelId } from "./EditorLayout";

// matchMedia moqué : les requêtes « (min-width: Npx) » suivent window.innerWidth
function setWidth(width: number) {
  window.innerWidth = width;
  window.matchMedia = ((query: string) => {
    const min = Number(query.match(/min-width:\s*(\d+)px/)?.[1] ?? 0);
    return { matches: width >= min, media: query, onchange: null, addEventListener() {}, removeEventListener() {},
      addListener() {}, removeListener() {}, dispatchEvent: () => false };
  }) as unknown as typeof window.matchMedia;
}
const original = window.matchMedia;
afterEach(() => { cleanup(); window.matchMedia = original; });

function layout(tab: PanelId = "inspector", onTab = vi.fn()) {
  return render(
    <NextIntlClientProvider locale="fr" messages={fr}>
      <EditorLayout header={<p>en-tête</p>} preview={<canvas data-testid="apercu" />} timeline={<p>pistes</p>}
        renderBar={<button type="button">Rendre</button>} tab={tab} onTab={onTab}
        panels={[
          { id: "inspector", label: "Inspecteur", content: <p>réglages de la sélection</p> },
          { id: "style", label: "Style", content: <p>réglages du style</p> },
          { id: "add", label: "Ajouter", content: <p>ajouts</p> },
        ]} />
    </NextIntlClientProvider>);
}

describe("agencement de l'éditeur", () => {
  it("< 768 px : panneaux en onglets (Inspecteur / Style / Ajouter), seul l'onglet actif est rendu", () => {
    setWidth(360);
    const onTab = vi.fn();
    layout("inspector", onTab);
    const tabs = within(screen.getByRole("tablist")).getAllByRole("tab");
    expect(tabs.map((t) => t.textContent)).toEqual(["Inspecteur", "Style", "Ajouter"]);
    expect(screen.getByRole("tab", { name: "Inspecteur" }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByText("réglages de la sélection")).toBeTruthy();
    // seul l'onglet actif est rendu : les libellés de champ restent uniques dans la page
    expect(screen.queryByText("réglages du style")).toBeNull();
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Style" }));
    expect(onTab).toHaveBeenCalledWith("style");
  });

  it("≥ 768 px : panneaux côte à côte, sans onglets", () => {
    setWidth(1440);
    layout();
    expect(screen.queryByRole("tablist")).toBeNull();
    for (const text of ["réglages de la sélection", "réglages du style", "ajouts"]) expect(screen.getByText(text)).toBeTruthy();
    expect(screen.getByRole("region", { name: "Style" })).toBeTruthy();
  });

  it("change d'agencement quand la largeur franchit 768 px", () => {
    setWidth(1440);
    const listeners: (() => void)[] = [];
    const mq = window.matchMedia;
    window.matchMedia = ((q: string) => ({ ...mq(q), matches: window.innerWidth >= 768,
      addEventListener: (_: string, cb: () => void) => { listeners.push(cb); }, removeEventListener() {} })) as unknown as typeof window.matchMedia;
    layout();
    expect(screen.queryByRole("tablist")).toBeNull();
    act(() => { window.innerWidth = 390; listeners.forEach((cb) => cb()); });
    expect(screen.getByRole("tablist")).toBeTruthy();
  });

  it.each([360, 1440])("à %i px : timeline dans un conteneur qui défile horizontalement, aperçu et rendu présents", (w) => {
    setWidth(w);
    layout();
    expect(screen.getByText("pistes").closest("[data-scroll-x]")).toBeTruthy();
    expect(screen.getByTestId("apercu")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Rendre" })).toBeTruthy();
  });
});
