import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useState } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";
import type { Boxes } from "@/lib/stage";
import type { EditorData, Montage, Plan } from "@/lib/types";
import StageOverlay, { StageTools } from "./StageOverlay";
import type { ElementId } from "@/lib/stage";

// aperçu affiché à 540 × 960 px : 1 px écran = 2 px de sortie
beforeEach(() => {
  vi.stubGlobal("ResizeObserver", class { constructor(private cb: () => void) {} observe() { this.cb(); } disconnect() {} });
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(
    { left: 0, top: 0, width: 540, height: 960, right: 540, bottom: 960, x: 0, y: 0, toJSON: () => ({}) } as DOMRect);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const plan: Plan = { start: 100, end: 110, fps: 10, fps_str: "10/1", src_w: 1920, src_h: 1080, frames: 100, shots: [
  { a: 0, b: 100, layout: Array(100).fill("S0"), x: Array(100).fill(0.5), zoom: Array(100).fill(1080), sx: null, sy: null,
    size: null, box: null }] };
const data = { plan, stack_spans: [], templates: { classic: {}, gaming: { layout: "camsplit" } }, fonts: [
  { label: "Montserrat", ass: "Montserrat Black", bold: false, scale: 1 }],
  words: [{ w: " salut", s: 100, e: 100.5, p: 1 }, { w: " toi", s: 100.5, e: 101, p: 1 }], word_offset: 0,
  clip: { id: 1, title: "Mon titre" },
  video: { id: 1, width: 1920, height: 1080, fps: 10, duration: 600, title: null, cam_box: [0, 0, 400, 300] } } as unknown as EditorData;
const band = { start: 100, end: 102, text: "Coucou", y: 1500, font: "Montserrat Black", bold: false, size: 64,
  color: "#FFFFFF", background: "#000000", padding: 18, full_width: false };
const montage = (over: Partial<Montage> = {}) => ({ trim: { start: 100, end: 110 }, framing: [], words: {}, title: {},
  style: { template: "classic", overrides: {} }, bands: [band], broll: [], music: [], cuts: [], voice_volume: 1,
  hook_keyword: null, ...over }) as Montage;
const boxes: Boxes = { title: { box: [300, 204, 780, 308], band: 0 },
  subs: [{ start: 0, end: 1, w: 400, h: 94, y: 1380, words: [0, 1] }],
  bands: [{ box: [400, 1482, 680, 1582], start: 0, end: 2 }] };

function setup(m = montage()) {
  const props = { dispatch: vi.fn(), edit: vi.fn(), endEdit: vi.fn(), onLive: vi.fn(), onPause: vi.fn(), onReframe: vi.fn(),
    onCam: vi.fn() };
  // comme l'éditeur : la sélection est partagée par le calque et la barre contextuelle posée au-dessus
  function Harness() {
    const [selected, onSelect] = useState<ElementId | null>(null);
    const [editing, onEditing] = useState<ElementId | null>(null);
    return (<>
      {selected && <StageTools data={data} montage={m} boxes={boxes} dispatch={props.dispatch} id={selected}
                               onEdit={() => onEditing(selected)} onDone={() => onSelect(null)} onReframe={props.onReframe} onCam={props.onCam} />}
      <StageOverlay data={data} montage={m} boxes={boxes} band={0} time={100.5} outTime={0.5} readOnly={false} live={null} {...props}
                    selected={selected} onSelect={onSelect} editing={editing} onEditing={onEditing} />
    </>);
  }
  render(<NextIntlClientProvider locale="fr" messages={fr} timeZone="Europe/Paris"><Harness /></NextIntlClientProvider>);
  return { ...props, stage: screen.getByRole("application") };
}
// point en px de sortie → événement en px écran
const at = (x: number, y: number) => ({ clientX: x / 2, clientY: y / 2, button: 0, pointerId: 1 });

it("clic sur le titre : sélection et barre flottante ; masquer", () => {
  const p = setup();
  fireEvent.pointerDown(p.stage, at(540, 250));
  fireEvent.pointerUp(p.stage, at(540, 250));
  fireEvent.click(screen.getByRole("button", { name: "Masquer le titre" }));
  expect(p.dispatch).toHaveBeenCalledWith({ type: "setTitle", patch: { enabled: false } });
});

it("barre contextuelle : outils du bandeau, taille, pleine largeur, fermer", () => {
  const p = setup();
  fireEvent.pointerDown(p.stage, at(540, 1530));
  fireEvent.pointerUp(p.stage, at(540, 1530));
  expect(screen.getByRole("toolbar", { name: "Outils du texte" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Texte plus grand" }));
  expect(p.dispatch).toHaveBeenLastCalledWith({ type: "updateItem", key: "bands", index: 0, patch: { size: 70 } });
  fireEvent.click(screen.getByRole("button", { name: "Pleine largeur" }));
  expect(p.dispatch).toHaveBeenLastCalledWith({ type: "updateItem", key: "bands", index: 0, patch: { full_width: true } });
  fireEvent.click(screen.getByRole("button", { name: "Fermer (Échap)" }));
  expect(screen.queryByRole("toolbar")).toBeNull();
});

it("glisser les sous-titres : mouvement immédiat, puis une seule retouche au lâcher", () => {
  const p = setup();
  fireEvent.pointerDown(p.stage, at(540, 1380));
  fireEvent.pointerMove(p.stage, at(640, 1300));
  fireEvent.pointerMove(p.stage, at(740, 1280));
  expect(p.onPause).toHaveBeenCalled();
  expect(p.onLive).toHaveBeenLastCalledWith({ name: "sub", dx: 200, dy: -100, scale: 1 });
  fireEvent.pointerUp(p.stage, at(740, 1280));
  expect(p.dispatch).toHaveBeenCalledTimes(1);
  expect(p.dispatch).toHaveBeenCalledWith({ type: "batch", actions: [
    { type: "setStyle", field: "x", value: 740 }, { type: "setStyle", field: "y", value: 1280 }] });
});

it("aimantation au centre : un titre lâché près du milieu reste centré", () => {
  const p = setup();
  fireEvent.pointerDown(p.stage, at(540, 250));
  fireEvent.pointerMove(p.stage, at(550, 450));
  expect(p.onLive).toHaveBeenLastCalledWith({ name: "title", dx: 0, dy: 200, scale: 1 });
  fireEvent.pointerUp(p.stage, at(550, 450));
  expect(p.dispatch).toHaveBeenCalledWith({ type: "setStyle", field: "title_bar", value: { margin_v: 420 } });
});

it("double-clic sur un bandeau : texte modifié sur place, Entrée valide", () => {
  const p = setup();
  fireEvent.doubleClick(p.stage, at(540, 1530));
  const input = screen.getByRole("textbox", { name: "Modifier le texte (double-clic)" });
  fireEvent.change(input, { target: { value: "Nouveau" } });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(p.dispatch).toHaveBeenCalledWith({ type: "updateItem", key: "bands", index: 0, patch: { text: "Nouveau" } });
  expect(p.dispatch).toHaveBeenCalledTimes(1);   // le blur qui suit ne valide pas une deuxième fois
});

it("double-clic sur les sous-titres : la phrase réécrite", () => {
  const p = setup();
  fireEvent.doubleClick(p.stage, at(540, 1380));
  const input = screen.getByRole("textbox");
  expect((input as HTMLTextAreaElement).value).toBe("salut toi");
  fireEvent.change(input, { target: { value: "bonjour toi" } });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(p.dispatch).toHaveBeenCalledWith({ type: "setWords", words: { 0: { text: "bonjour" } } });
});

it("clavier : flèches déplacent, Suppr supprime le bandeau, Échap désélectionne", () => {
  const p = setup();
  fireEvent.pointerDown(p.stage, at(540, 1530));
  fireEvent.pointerUp(p.stage, at(540, 1530));
  fireEvent.keyDown(p.stage, { key: "ArrowUp", shiftKey: true });
  expect(p.edit).toHaveBeenCalledWith("stage:nudge:band0", { type: "updateItem", key: "bands", index: 0, patch: { y: 1480 } });
  fireEvent.keyDown(p.stage, { key: "Delete" });
  expect(p.dispatch).toHaveBeenCalledWith({ type: "removeItem", key: "bands", index: 0 });
});

it("webcam + jeu : la limite glissée change la hauteur de la webcam, en un seul geste", () => {
  const p = setup(montage({ style: { template: "gaming", overrides: {} } }));
  fireEvent.pointerDown(p.stage, at(200, 608));
  fireEvent.pointerMove(p.stage, at(200, 700));
  fireEvent.pointerMove(p.stage, at(200, 808));
  expect(p.edit).toHaveBeenLastCalledWith("stage:cam", { type: "setStyle", field: "camsplit", value: { cam_h: 808 } });
  fireEvent.pointerUp(p.stage, at(200, 808));
  expect(p.endEdit).toHaveBeenCalled();
});

it("image : glisser recadre, double-clic ouvre le recadrage", () => {
  const p = setup();
  fireEvent.pointerDown(p.stage, at(540, 900));
  fireEvent.pointerMove(p.stage, at(440, 900));
  expect(p.edit).toHaveBeenLastCalledWith("stage:pan", expect.objectContaining({ type: "setFraming" }));
  fireEvent.pointerUp(p.stage, at(440, 900));
  expect(p.endEdit).toHaveBeenCalled();
  act(() => { fireEvent.doubleClick(p.stage, at(540, 900)); });
  expect(p.onReframe).toHaveBeenCalled();
});

it("deux doigts sur l'image : zoom, en un seul geste", () => {
  const p = setup();
  fireEvent.pointerDown(p.stage, { ...at(440, 900), pointerId: 1 });
  fireEvent.pointerDown(p.stage, { ...at(640, 900), pointerId: 2 });
  fireEvent.pointerMove(p.stage, { ...at(740, 900), pointerId: 2 });   // écart 200 → 300 : ×1,5
  expect(p.edit).toHaveBeenLastCalledWith("stage:pan", { type: "setFraming",
    framing: [expect.objectContaining({ start: 100, end: 110, zoom: 720 })] });
  fireEvent.pointerUp(p.stage, { ...at(740, 900), pointerId: 2 });
  expect(p.endEdit).toHaveBeenCalled();
});

it("au clavier : Entrée sélectionne le premier élément, Tab passe au suivant", () => {
  const p = setup();
  fireEvent.keyDown(p.stage, { key: "Enter" });
  expect(screen.getByRole("toolbar", { name: "Outils du texte" })).toBeTruthy();   // bandeau, au-dessus
  fireEvent.keyDown(p.stage, { key: "Tab" });
  expect(screen.getByRole("toolbar", { name: "Outils du titre" })).toBeTruthy();
  fireEvent.keyDown(p.stage, { key: "Escape" });
  expect(screen.queryByRole("toolbar")).toBeNull();
});

it("édition : Échap rend la main à l'aperçu, rien n'est modifié", () => {
  const p = setup();
  fireEvent.doubleClick(p.stage, at(540, 250));
  expect(p.onPause).toHaveBeenCalled();
  const input = screen.getByRole("textbox");
  fireEvent.change(input, { target: { value: "autre" } });
  fireEvent.keyDown(input, { key: "Escape" });
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(document.activeElement).toBe(p.stage);
  expect(p.dispatch).not.toHaveBeenCalled();
});
