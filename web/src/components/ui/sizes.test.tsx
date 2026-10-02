import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { Button } from "./button";
import { Input } from "./input";
import { SelectTrigger } from "./select";
import { Select } from "./select";
import { Tabs, TabsList, TabsTrigger } from "./tabs";

afterEach(cleanup);

// Cibles tactiles de 40 px : on vérifie les classes de taille
it("Input à 40 px", () => {
  render(<Input aria-label="x" />);
  expect(screen.getByLabelText("x").className).toContain("h-10");
});

it("déclencheur de Select à 40 px", () => {
  render(<Select><SelectTrigger aria-label="s" /></Select>);
  expect(screen.getByLabelText("s").className).toContain("data-[size=default]:h-10");
  expect(screen.getByLabelText("s").className).toContain("data-[size=sm]:h-10");
});

it("onglet à 40 px", () => {
  render(<Tabs defaultValue="a"><TabsList><TabsTrigger value="a">A</TabsTrigger></TabsList></Tabs>);
  expect(screen.getByRole("tab").className).toContain("min-h-10");
});

it("Button sm : 40 px sous 768 px, 32 px au-dessus", () => {
  render(<Button size="sm">ok</Button>);
  const cls = screen.getByRole("button").className;
  expect(cls).toContain("min-h-10");
  expect(cls).toContain("md:min-h-8");
});
