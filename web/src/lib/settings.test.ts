import { expect, it } from "vitest";
import { parseTab } from "./settings";

it("onglet connu conservé, sinon profil", () => {
  expect(parseTab("security")).toBe("security");
  expect(parseTab("appearance")).toBe("appearance");
  expect(parseTab("nimporte")).toBe("profile");
  expect(parseTab(["security", "x"])).toBe("profile");
  expect(parseTab(undefined)).toBe("profile");
});
