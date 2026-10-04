import { expect, it } from "vitest";
import type { CardClip, MeVideo } from "./backoffice";
import { filterClips, recentClips, summary } from "./clips";

const clip = (id: number, status: CardClip["status"]): CardClip =>
  ({ id, title: `c${id}`, duration: 30, status, edited: false, has_render: status === "ready" });
const VIDEOS: MeVideo[] = [
  { id: 1, title: "A", channel: null, duration_s: 600, created_at: "2026-01-01", state: "done", parent_id: null, clips: [clip(3, "ready"), clip(1, "to_review")] },
  { id: 2, title: "B", channel: null, duration_s: 900, created_at: "2026-01-02", state: "done", parent_id: null, clips: [clip(7, "failed"), clip(5, "to_review")] },
];

it("filtre : garde les vidéos qui ont un clip de l'état, avec ces clips seulement", () => {
  expect(filterClips(VIDEOS, "all")).toBe(VIDEOS);
  const ready = filterClips(VIDEOS, "ready");
  expect(ready.map((v) => v.id)).toEqual([1]);
  expect(ready[0].clips.map((c) => c.id)).toEqual([3]);
  expect(filterClips(VIDEOS, "to_review").map((v) => v.clips.map((c) => c.id))).toEqual([[1], [5]]);
  expect(filterClips(VIDEOS, "rendering")).toEqual([]);
});

it("récents : les n clips aux id les plus grands", () => {
  expect(recentClips(VIDEOS, 3).map((c) => c.id)).toEqual([7, 5, 3]);
  expect(recentClips(VIDEOS, 10)).toHaveLength(4);
  expect(recentClips([], 6)).toEqual([]);
});

it("résumé : total et prêts", () => {
  expect(summary(VIDEOS)).toEqual({ total: 4, ready: 1 });
  expect(summary([])).toEqual({ total: 0, ready: 0 });
});
