import { afterEach, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";

vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children, ...rest }: { href: { params: { id: number } }; children: React.ReactNode }) =>
    <a href={`/app/clips/${href.params.id}`} {...rest}>{children}</a>,
}));
vi.mock("@/lib/api", () => ({ BACKEND: "/backend" }));

import RecentClipsTable, { type RecentLabels } from "./RecentClipsTable";
import type { CardClip } from "@/lib/backoffice";

afterEach(cleanup);

const clips: CardClip[] = [
  { id: 13, title: "Un titre de clip vraiment très long pour vérifier la troncature", duration: 75, status: "ready", edited: true, has_render: true },
  { id: 12, title: "Sans rendu", duration: 30, status: "rendering", edited: false, has_render: false },
];
const labels: RecentLabels = {
  caption: "Derniers clips", clip: "Clip", status: "État", duration: "Durée", edited: "Retouché", action: "Action",
  yes: "Oui", no: "Non", open: "Ouvrir", noThumb: "Pas encore d'aperçu",
  statuses: { ready: "Prêt", rendering: "Rendu en cours", failed: "Échec", to_review: "À revoir" },
  openClip: { 13: "Ouvrir le clip 13", 12: "Ouvrir le clip 12" },
};

it("tableau : miniature 40×72, titre tronqué avec title, état, durée, retouché, action Ouvrir", () => {
  render(<RecentClipsTable clips={clips} labels={labels} />);
  const table = screen.getByRole("table");
  const row = within(table).getAllByRole("row")[1];
  const title = within(row).getByText(clips[0].title);
  expect(title.getAttribute("title")).toBe(clips[0].title);
  expect(title.className).toContain("line-clamp-2");
  const thumb = within(row).getByTestId("thumb");
  expect(thumb.className).toContain("w-10");
  expect(thumb.className).toContain("h-[72px]");
  expect(thumb.querySelector("img")?.getAttribute("src")).toContain("/backend/clips/13/thumb.jpg");
  expect(within(row).getByText("Prêt")).toBeTruthy();
  expect(within(row).getByText("1:15")).toBeTruthy();
  expect(within(row).getByText("Oui")).toBeTruthy();
  const open = within(row).getByRole("link", { name: "Ouvrir le clip 13" });
  expect(open.getAttribute("href")).toBe("/app/clips/13");
  expect(open.textContent).toBe("Ouvrir");
});

it("sans rendu : pas d'image, une icône nommée ; sous 768 px, une liste de cartes", () => {
  render(<RecentClipsTable clips={clips} labels={labels} />);
  expect(screen.getAllByRole("img", { name: "Pas encore d'aperçu" }).length).toBeGreaterThan(0);
  const list = screen.getByRole("list", { name: "Derniers clips" });
  expect(list.className).toContain("md:hidden");
  const items = within(list).getAllByRole("listitem");
  expect(items).toHaveLength(2);
  // carte compacte : un seul lien vers le clip, nommé par son contenu (titre, état, durée, « retouché »)
  const card = within(items[0]).getByRole("link");
  expect(card.getAttribute("href")).toBe("/app/clips/13");
  expect(card.hasAttribute("aria-label")).toBe(false);
  expect(within(items[0]).getByRole("link", { name: /Un titre de clip.*Prêt.*1:15 · Retouché/ })).toBe(card);
});
