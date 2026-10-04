import { expect, it } from "vitest";
import type { MeVideo } from "./backoffice";
import { groupByOrigin } from "./clips";

const clip = (id: number, status: "ready" | "to_review" | "rendering" | "failed" = "to_review", has_render = true) =>
  ({ id, title: `c${id}`, duration: 30, status, edited: false, has_render });
const v = (o: Partial<MeVideo> & { id: number }): MeVideo =>
  ({ title: "Rediff", channel: "Chaîne", duration_s: 3600, created_at: "2026-10-04T10:00:00Z", state: "done",
     parent_id: null, at_s: null, clips: [], ...o });

it("un lot de passages devient une seule section, clips rendus en grille triés par minutage", () => {
  const videos = [
    v({ id: 1, title: "Ma rediff", duration_s: 7200 }),                                // vidéo d'origine, sans clip
    v({ id: 3, parent_id: 1, at_s: 3000, clips: [clip(31)] }),
    v({ id: 2, parent_id: 1, at_s: 1200, clips: [clip(21)] }),
    v({ id: 4, parent_id: 1, at_s: 500, state: "failed" }),                           // passage sans clip
    v({ id: 5, parent_id: 1, at_s: 800, state: "processing" }),                       // en cours : carte d'avancement
    v({ id: 6, parent_id: 1, at_s: 900, clips: [clip(61, "rendering", false)] }),     // pas encore rendu
    v({ id: 9, title: "Courte", clips: [clip(91, "ready")] }),
  ];
  const groups = groupByOrigin(videos, "all");
  expect(groups.map((g) => g.id)).toEqual([1, 9]);
  const lot = groups[0];
  expect(lot.title).toBe("Ma rediff");
  expect(lot.duration_s).toBe(7200);
  expect(lot.clips.map((c) => [c.id, c.at_s])).toEqual([[21, 1200], [31, 3000]]);
  expect(lot.empty).toBe(1);
  expect(lot.preparing).toBe(2);
  expect(groups[1].clips.map((c) => c.id)).toEqual([91]);
});

it("filtre : seuls les clips de l'état demandé ; section vide retirée", () => {
  const videos = [v({ id: 1 }), v({ id: 2, parent_id: 1, at_s: 10, clips: [clip(21, "ready")] }),
    v({ id: 3, parent_id: 1, at_s: 20, clips: [clip(31)] }), v({ id: 9, clips: [clip(91)] })];
  expect(groupByOrigin(videos, "ready").map((g) => [g.id, g.clips.map((c) => c.id)])).toEqual([[1, [21]]]);
});

it("vidéo d'origine absente (supprimée) : la section prend le titre du premier passage", () => {
  const groups = groupByOrigin([v({ id: 2, parent_id: 1, title: "Rediff · 0:20:00", at_s: 1200, clips: [clip(21)] })], "all");
  expect(groups[0].title).toBe("Rediff · 0:20:00");
});
