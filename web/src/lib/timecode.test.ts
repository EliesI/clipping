import { expect, it } from "vitest";
import { formatTimecode, minutesFor, parseTimecode } from "./timecode";

it("lit hh:mm:ss, mm:ss et des secondes", () => {
  expect(parseTimecode("01:02:03")).toBe(3723);
  expect(parseTimecode("2:03")).toBe(123);
  expect(parseTimecode(" 75 ")).toBe(75);
  expect(parseTimecode("00:00:12.5")).toBe(12.5);
  for (const bad of ["", "1:60", "1:02:60", "abc", "-5", "1::2"]) expect(parseTimecode(bad)).toBeNull();
});

it("écrit hh:mm:ss (seconde inférieure)", () => {
  expect(formatTimecode(0)).toBe("00:00:00");
  expect(formatTimecode(3723.9)).toBe("01:02:03");
  expect(formatTimecode(600.6)).toBe("00:10:00");
});

it("compte les minutes commencées comme l'API", () => {
  expect(minutesFor(10)).toBe(1);
  expect(minutesFor(60)).toBe(1);
  expect(minutesFor(60.001)).toBe(2);
  expect(minutesFor(7200.0000001)).toBe(120);
});
