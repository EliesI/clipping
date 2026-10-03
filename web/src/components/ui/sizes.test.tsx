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

// Zone cliquable étendue par pseudo-élément (visuel inchangé)
import { Checkbox } from "./checkbox";
import { RadioGroup, RadioGroupItem } from "./radio-group";
import { Switch } from "./switch";

it("Checkbox : zone cliquable d'au moins 40 px", () => {
  render(<Checkbox aria-label="c" />);
  expect(screen.getByLabelText("c").className).toContain("after:-inset-3");
});

it("RadioGroupItem : zone cliquable d'au moins 40 px", () => {
  render(<RadioGroup><RadioGroupItem value="a" aria-label="r" /></RadioGroup>);
  expect(screen.getByLabelText("r").className).toContain("after:-inset-3");
});

it.each(["default", "sm"] as const)("Switch %s : zone cliquable d'au moins 40 px dans les deux axes", (size) => {
  render(<Switch size={size} aria-label="s" />);
  const cls = screen.getByLabelText("s").className;
  expect(cls).toContain("after:-inset-x-3");
  // 14 px (sm) + 2 × 13 px = 40 px
  expect(cls).toContain("after:-inset-y-[13px]");
});
