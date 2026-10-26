import { expect, it } from "vitest";
import { APP_PATH, STATS_FILTER } from "./stats";

it("pages de l'app écartées des statistiques, pages publiques envoyées", () => {
  const w = {} as { clipyStats: (t: string, p: { url: string }) => unknown };
  new Function("window", STATS_FILTER)(w);
  expect(w.clipyStats("event", { url: "/fr/app/clips?x=1" })).toBe(false);
  expect(w.clipyStats("event", { url: "/app" })).toBe(false);
  expect(w.clipyStats("event", { url: "/fr" })).toEqual({ url: "/fr" });
  expect(w.clipyStats("event", { url: "/en/application-guide" })).toEqual({ url: "/en/application-guide" });
  expect(APP_PATH.test("/fr/app")).toBe(true);
});
