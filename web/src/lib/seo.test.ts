import { afterEach, expect, it, vi } from "vitest";
import { robotsFor } from "./seo";
import robots from "../app/robots";

afterEach(() => vi.unstubAllEnvs());

it("noindex hors prod, indexable en prod", () => {
  expect(robotsFor("prod")).toBeUndefined();
  expect(robotsFor("local")).toEqual({ index: false, follow: false });
  expect(robotsFor(undefined)).toEqual({ index: false, follow: false });
});

it("robots.txt selon CF_ENV", () => {
  vi.stubEnv("CF_ENV", "local");
  expect(robots()).toEqual({ rules: { userAgent: "*", disallow: "/" } });
  vi.stubEnv("CF_ENV", "prod");
  expect(robots()).toEqual({ rules: { userAgent: "*", allow: "/", disallow: ["/fr/app", "/en/app", "/backend/"] } });
});
