import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { Film } from "lucide-react";
import StatCard from "./StatCard";

afterEach(cleanup);

it("affiche libellé, valeur et indice", () => {
  render(<StatCard label="Clips" value="42" hint="+3 cette semaine" icon={Film} />);
  expect(screen.getByText("Clips")).toBeTruthy();
  expect(screen.getByText("42")).toBeTruthy();
  expect(screen.getByText("+3 cette semaine")).toBeTruthy();
});

it("sans indice ni icône", () => {
  const { container } = render(<StatCard label="Clips" value="42" />);
  expect(container.querySelector("svg")).toBeNull();
});
