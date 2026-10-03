import { describe, expect, it } from "vitest";
import fr from "../../messages/fr.json";
import { ApiError, ConflictError, TooBigError, ValidationError } from "./api";
import type { Msg } from "./msg";
import { apiErrorMsg, assetKind, canStack, fmtTime, freeSpan, insertedIndex, newBand, newBroll, newMusic, renderBlocked, saveLabel, styleValue, titleBar } from "./panels";
import type { EditorData, Montage } from "./types";

const data = { templates: { classic: { size: 80, highlight: "#FFD400", title_bar: { size: 72, margin_v: 220 } } } } as unknown as EditorData;
const mont = (overrides: Record<string, unknown>) =>
  ({ style: { template: "classic", overrides }, trim: { start: 100, end: 110 } }) as unknown as Montage;
const trim = { start: 100, end: 110 };

describe("style effectif", () => {
  it("valeur du montage, sinon du modèle ; une valeur nulle retouchée reste nulle", () => {
    expect(styleValue(data, mont({}), "size")).toBe(80);
    expect(styleValue(data, mont({ size: 96 }), "size")).toBe(96);
    expect(styleValue(data, mont({ highlight: null }), "highlight")).toBeNull();
  });
  it("barre de titre : modèle complété par les champs retouchés", () => {
    expect(titleBar(data, mont({ title_bar: { size: 60 } }))).toEqual({ size: 60, margin_v: 220 });
  });
});

describe("cadrage", () => {
  it("écran partagé seulement dans un intervalle à deux personnes", () => {
    expect(canStack(101, 103, [[100, 104]])).toBe(true);
    expect(canStack(99, 103, [[100, 104]])).toBe(false);
    expect(canStack(101, 103, [])).toBe(false);
  });
  it("partie libre d'un plan : le plus grand trou entre les segments retouchés", () => {
    expect(freeSpan(100, 110, [])).toEqual({ start: 100, end: 110 });
    expect(freeSpan(100, 110, [{ start: 101, end: 103 }, { start: 108, end: 112 }])).toEqual({ start: 103, end: 108 });
    expect(freeSpan(100, 110, [{ start: 95, end: 115 }])).toBeNull();
  });
  it("index du segment inséré dans la liste triée", () => {
    const seg = { start: 105, end: 106 };
    expect(insertedIndex([{ start: 100, end: 101 }, { start: 107, end: 108 }], seg)).toBe(1);
  });
});

describe("éléments ajoutés", () => {
  it("bande de 3 s à la tête de lecture, ramenée dans les bornes", () => {
    expect(newBand(102, trim)).toMatchObject({ start: 102, end: 105, y: 1560, full_width: true });
    expect(newBand(109, trim)).toMatchObject({ start: 107, end: 110 });
    expect(newBand(50, trim)).toMatchObject({ start: 100, end: 103, text: "Texte" });
    expect(newBand(102, trim, "Text")).toMatchObject({ text: "Text" });
  });
  it("B-roll : durée du fichier, 3 s pour une image, jamais au-delà du clip", () => {
    expect(newBroll("a.mp4", 2, 104, trim)).toMatchObject({ start: 104, end: 106, asset: "a.mp4", fit: "cover" });
    expect(newBroll("a.png", null, 104, trim)).toMatchObject({ start: 104, end: 107 });
    expect(newBroll("long.mp4", 60, 104, trim)).toMatchObject({ start: 100, end: 110 });
  });
  it("musique jusqu'à la fin du fichier ou du clip", () => {
    expect(newMusic("m.mp3", 3, 102, trim)).toMatchObject({ start: 102, end: 105, volume: 0.25 });
    expect(newMusic("m.mp3", 300, 102, trim)).toMatchObject({ start: 100, end: 110 });
    expect(newMusic("m.mp3", null, 106, trim)).toMatchObject({ start: 106, end: 110 });
  });
  it("genre d'un fichier importé", () => {
    expect(assetKind("Son.MP3")).toBe("audio");
    expect(assetKind("plan.mp4")).toBe("visual");
  });
});

// les fonctions renvoient des clés de traduction : chacune doit exister (fr.json fait foi, la parité EN est testée à part)
const exists = (key: string) => key.split(".").reduce<unknown>((o, k) => (o as Record<string, unknown> | undefined)?.[k], fr);
const known = (m: Msg | null) => { if (m) expect(typeof exists(m.key), m.key).toBe("string"); return m; };

describe("libellés (clés de traduction)", () => {
  it("état d'enregistrement", () => {
    expect(known(saveLabel("idle", [], false))).toBeNull();
    expect(known(saveLabel("saved", [], false))).toEqual({ key: "editor.save.saved" });
    expect(known(saveLabel("saved", [], true))).toEqual({ key: "editor.save.pending" });
    expect(known(saveLabel("saving", [], true))).toEqual({ key: "editor.save.saving" });
    expect(known(saveLabel("conflict", [], false))).toEqual({ key: "editor.save.conflict" });
    // messages de validation de l'API (en français) affichés tels quels : dette assumée (spec §4.5)
    expect(known(saveLabel("invalid", ["bande 1 : hors des bornes du clip", "x"], true)))
      .toEqual({ key: "editor.save.invalid", values: { detail: "bande 1 : hors des bornes du clip ; x" } });
    expect(known(saveLabel("error", ["HTTP 500"], false))).toEqual({ key: "editor.save.error" });
  });
  it("raison pour laquelle le rendu n'est pas possible", () => {
    const at = { readOnly: false, state: "saved" as const, pending: false, untouched: false };
    expect(renderBlocked(at)).toBeNull();
    expect(known(renderBlocked({ ...at, readOnly: true }))).toEqual({ key: "editor.render.blocked.readOnly" });
    expect(known(renderBlocked({ ...at, state: "conflict" }))).toEqual({ key: "editor.render.blocked.conflict" });
    expect(known(renderBlocked({ ...at, pending: true }))).toEqual({ key: "editor.render.blocked.pending" });
    expect(known(renderBlocked({ ...at, state: "saving" }))).toEqual({ key: "editor.render.blocked.pending" });
    expect(known(renderBlocked({ ...at, state: "invalid" }))).toEqual({ key: "editor.render.blocked.invalid" });
    // erreur passagère (réseau, serveur) : rien à corriger, l'enregistrement est retenté
    expect(known(renderBlocked({ ...at, state: "error" }))).toEqual({ key: "editor.render.blocked.error" });
    expect(known(renderBlocked({ ...at, untouched: true }))).toEqual({ key: "editor.render.blocked.untouched" });
  });
  it("erreurs de l'API : message du site selon le statut, détail brut seulement pour la validation (422)", () => {
    expect(known(apiErrorMsg(new ApiError(404, ["Clip introuvable"])))).toEqual({ key: "editor.errors.notFound" });
    expect(known(apiErrorMsg(new ApiError(403, ["x"])))).toEqual({ key: "editor.errors.forbidden" });
    expect(known(apiErrorMsg(new ConflictError(["x"])))).toEqual({ key: "editor.errors.conflict" });
    expect(known(apiErrorMsg(new ApiError(413, ["x"])))).toEqual({ key: "editor.errors.tooLarge" });
    expect(known(apiErrorMsg(new ApiError(415, ["x"])))).toEqual({ key: "editor.errors.unsupported" });
    expect(known(apiErrorMsg(new ApiError(429, ["x"])))).toEqual({ key: "editor.errors.tooMany" });
    expect(known(apiErrorMsg(new ApiError(502, ["x"])))).toEqual({ key: "editor.errors.server" });
    expect(known(apiErrorMsg(new ValidationError(["durée invalide", "y"]))))
      .toEqual({ key: "editor.errors.validation", values: { detail: "durée invalide ; y" } });
    expect(known(apiErrorMsg(new TooBigError("audio")))).toEqual({ key: "editor.errors.fileTooBigAudio" });
    expect(known(apiErrorMsg(new TooBigError("visual")))).toEqual({ key: "editor.errors.fileTooBigVisual" });
    expect(known(apiErrorMsg(new TypeError("Failed to fetch")))).toEqual({ key: "editor.errors.unreachable" });
    expect(known(apiErrorMsg(new Error("?")))).toEqual({ key: "editor.errors.generic" });
  });
  it("temps avec la décimale de la langue", () => {
    expect(fmtTime(3.5)).toBe("3,50 s");
    expect(fmtTime(3.5, "en")).toBe("3.50 s");
  });
});
