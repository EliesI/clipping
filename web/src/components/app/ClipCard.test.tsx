import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import ClipCard from "./ClipCard";
import { formatDuration } from "@/lib/backoffice";

afterEach(cleanup);
const href = { pathname: "/app/clips/[id]" as const, params: { id: 4 } };
const wrapper = ({ children }: { children: React.ReactNode }) =>
  <NextIntlClientProvider locale="fr" messages={{}}>{children}</NextIntlClientProvider>;
const labels = { edited: "retouché", status: "Prêt" };
const clip = { id: 4, title: "Le pari", duration: 75, status: "ready" as const, edited: true, has_render: true, thumb_v: 1700000000 };

it("affiche titre, durée, état, badge et lien vers le détail", () => {
  render(<ClipCard clip={clip} href={href} labels={labels} />, { wrapper });
  expect(screen.getByRole("link").getAttribute("href")).toBe("/fr/app/clips/4");
  expect(screen.getByText("Le pari")).toBeTruthy();
  expect(screen.getByText("1:15")).toBeTruthy();
  expect(screen.getByText("Prêt")).toBeTruthy();
  expect(screen.getByText("retouché")).toBeTruthy();
  const img = screen.getByTestId("thumb").querySelector("img");
  expect(img?.getAttribute("src")).toBe("/backend/clips/4/thumb.jpg?v=1700000000");   // versionnée : gardée en cache
  expect(img?.getAttribute("loading")).toBe("lazy");                                  // chargée près de l'écran
});

it("sans rendu : pas de miniature ni de badge", () => {
  render(<ClipCard clip={{ ...clip, has_render: false, edited: false }} href={href} labels={labels} />, { wrapper });
  expect(screen.getByTestId("thumb").querySelector("img")).toBeNull();
  expect(screen.queryByText("retouché")).toBeNull();
});

it("un titre de 200 caractères sans espace ne déborde pas", () => {
  render(<ClipCard clip={{ ...clip, title: "x".repeat(200) }} href={href} labels={labels} />, { wrapper });
  const cls = screen.getByText("x".repeat(200)).className;
  expect(cls.includes("break-words") || cls.includes("truncate")).toBe(true);
});

it("formatDuration", () => {
  expect([formatDuration(75), formatDuration(3725), formatDuration(9), formatDuration(null)])
    .toEqual(["1:15", "1:02:05", "0:09", ""]);
});
