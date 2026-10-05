import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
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
afterEach(() => { cleanup(); window.matchMedia = original; vi.restoreAllMocks(); });


function layout(tab: PanelId | null = "style", onTab = vi.fn(), selection: { content: React.ReactNode; onBack: () => void } | null = null) {
  return render(
    <NextIntlClientProvider locale="fr" messages={fr}>
      <EditorLayout header={<p>en-tête</p>} preview={<canvas data-testid="apercu" />} timeline={<p>pistes</p>}
        transcript={<p>texte du clip</p>} transcriptLabel="Texte" tab={tab} onTab={onTab} selection={selection}
        panels={[
          { id: "style", label: "Style", content: <p>réglages du style</p> },
          { id: "media", label: "Médias", content: <p>médias</p> },
        ]} />
    </NextIntlClientProvider>);
}

describe("agencement de l'éditeur (façon Opus Clip)", () => {
  it("≥ 768 px : transcription à gauche, aperçu, panneau ouvert, barre d'icônes ; l'icône active replie le panneau", () => {
    setWidth(1440);
    const onTab = vi.fn();
    layout("style", onTab);
    expect(screen.getByText("texte du clip").closest(".ed-left")).toBeTruthy();
    expect(screen.getByText("réglages du style")).toBeTruthy();
    expect(screen.queryByText("médias")).toBeNull();
    expect(screen.queryByRole("button", { name: "Texte" })).toBeNull();     // la transcription n'est pas une icône
    fireEvent.click(screen.getByRole("button", { name: "Style" }));
    expect(onTab).toHaveBeenCalledWith(null);
    fireEvent.click(screen.getByRole("button", { name: "Médias" }));
    expect(onTab).toHaveBeenCalledWith("media");
  });

  it("≥ 768 px : panneau replié, l'aperçu prend la place", () => {
    setWidth(1440);
    layout(null);
    expect(document.querySelector(".editor")?.getAttribute("data-panel")).toBe("closed");
    expect(screen.queryByText("réglages du style")).toBeNull();
  });

  it("< 768 px : la transcription devient une icône, ouverte par défaut", () => {
    setWidth(390);
    layout(null);
    expect(screen.getByRole("button", { name: "Texte" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByText("texte du clip")).toBeTruthy();
  });

  it("un bloc choisi dans la timeline remplace le panneau par ses réglages, avec un retour", () => {
    setWidth(1280);
    const onBack = vi.fn();
    layout("style", vi.fn(), { content: <p>réglages du bloc</p>, onBack });
    expect(screen.getByText("réglages du bloc")).toBeTruthy();
    expect(screen.queryByText("réglages du style")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Retour" }));
    expect(onBack).toHaveBeenCalled();
  });

  it("change d'agencement quand la largeur franchit 768 px", () => {
    setWidth(1440);
    const listeners: (() => void)[] = [];
    const mq = window.matchMedia;
    window.matchMedia = ((q: string) => ({ ...mq(q), matches: window.innerWidth >= 768,
      addEventListener: (_: string, cb: () => void) => { listeners.push(cb); }, removeEventListener() {} })) as unknown as typeof window.matchMedia;
    layout();
    expect(document.querySelector(".editor")?.getAttribute("data-layout")).toBe("wide");
    act(() => { window.innerWidth = 390; listeners.forEach((cb) => cb()); });
    expect(document.querySelector(".editor")?.getAttribute("data-layout")).toBe("narrow");
  });

  it.each([360, 1440])("à %i px : timeline dans un conteneur qui défile horizontalement, aperçu présent", (w) => {
    setWidth(w);
    layout();
    expect(screen.getByText("pistes").closest("[data-scroll-x]")).toBeTruthy();
    expect(screen.getByTestId("apercu")).toBeTruthy();
  });
});
