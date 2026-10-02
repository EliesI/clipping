import { afterEach, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import DataTable from "./DataTable";

afterEach(cleanup);
const rows = [{ id: 1, name: "Bravo", n: 2 }, { id: 2, name: "Alpha", n: 1 }];
const columns = [
  { key: "name", header: "Nom", cell: (r: typeof rows[0]) => r.name, sortValue: (r: typeof rows[0]) => r.name },
  { key: "n", header: "N", cell: (r: typeof rows[0]) => String(r.n) },
];

it("trie au clic sur un en-tête triable et expose aria-sort", () => {
  render(<DataTable columns={columns} rows={rows} rowKey={(r) => r.id} caption="Liste" />);
  const table = screen.getByRole("table");
  fireEvent.click(within(table).getByRole("button", { name: "Nom" }));
  const cells = within(table).getAllByRole("row").slice(1).map((r) => r.textContent);
  expect(cells[0]).toContain("Alpha");
  expect(within(table).getByRole("columnheader", { name: /Nom/ }).getAttribute("aria-sort")).toBe("ascending");
});

it("un second clic inverse le tri, une colonne non triable n'a pas de bouton", () => {
  render(<DataTable columns={columns} rows={rows} rowKey={(r) => r.id} caption="Liste" />);
  const table = screen.getByRole("table");
  const button = within(table).getByRole("button", { name: "Nom" });
  fireEvent.click(button);
  fireEvent.click(button);
  const cells = within(table).getAllByRole("row").slice(1).map((r) => r.textContent);
  expect(cells[0]).toContain("Bravo");
  expect(within(table).getByRole("columnheader", { name: /Nom/ }).getAttribute("aria-sort")).toBe("descending");
  expect(within(table).queryByRole("button", { name: "N" })).toBeNull();
});

it("propose aussi une liste de cartes (dl) pour les petits écrans", () => {
  const { container } = render(<DataTable columns={columns} rows={rows} rowKey={(r) => r.id} caption="Liste" />);
  const list = container.querySelector("ul.md\\:hidden");
  expect(list).toBeTruthy();
  expect(list!.querySelectorAll("dl")).toHaveLength(2);
  expect(container.querySelector("table")!.className).toContain("hidden md:table");
});

it("renderCard : carte compacte fournie sous 768 px", () => {
  render(<DataTable columns={columns} rows={rows} rowKey={(r) => r.id} caption="Liste" renderCard={(r) => <p>carte {r.name}</p>} />);
  const list = screen.getByRole("list", { name: "Liste" });
  expect(within(list).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["carte Bravo", "carte Alpha"]);
});
