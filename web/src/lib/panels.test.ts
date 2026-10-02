import { describe, expect, it } from "vitest";
import { assetKind, canStack, fmtTime, freeSpan, insertedIndex, newBand, newBroll, newMusic, renderBlocked, saveLabel, styleValue, titleBar } from "./panels";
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
    expect(newBand(50, trim)).toMatchObject({ start: 100, end: 103 });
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

describe("libellés", () => {
  it("état d'enregistrement", () => {
    expect(saveLabel("idle", [], false)).toBe("");
    expect(saveLabel("saved", [], false)).toBe("Enregistré");
    expect(saveLabel("saved", [], true)).toBe("Modifications non enregistrées");
    expect(saveLabel("saving", [], true)).toBe("Enregistrement…");
    expect(saveLabel("invalid", ["bande 1 : hors des bornes du clip"], true)).toBe("Montage refusé : bande 1 : hors des bornes du clip");
    expect(saveLabel("error", ["erreur 500"], false)).toBe("Échec de l'enregistrement : erreur 500 (nouvelle tentative automatique)");
  });
  it("raison pour laquelle le rendu n'est pas possible", () => {
    const at = { readOnly: false, state: "saved" as const, pending: false, untouched: false };
    expect(renderBlocked(at)).toBeNull();
    expect(renderBlocked({ ...at, readOnly: true })).toBe("La vidéo source a été supprimée");
    expect(renderBlocked({ ...at, state: "conflict" })).toBe("Montage modifié ailleurs : recharge la page");
    expect(renderBlocked({ ...at, pending: true })).toBe("En attente de l'enregistrement…");
    expect(renderBlocked({ ...at, state: "invalid" })).toBe("Corrige d'abord le montage");
    // erreur passagère (réseau, serveur) : rien à corriger, l'enregistrement est retenté
    expect(renderBlocked({ ...at, state: "error" })).toBe("Enregistrement impossible pour l'instant : nouvelle tentative automatique…");
    expect(renderBlocked({ ...at, untouched: true })).toBe("Aucune retouche à rendre pour l'instant");
  });
  it("temps avec virgule", () => {
    expect(fmtTime(3.5)).toBe("3,50 s");
  });
});
