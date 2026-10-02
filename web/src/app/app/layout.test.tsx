import { afterEach, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

const session = vi.hoisted(() => ({
  getUser: vi.fn(),
  requireUser: vi.fn(async (path: string) => { throw new Error(`redirection vers la connexion (${path})`); }),
  getLanding: vi.fn(async () => ({ product_name: "ClipFactory", plans: [], demo: [] })),
}));
vi.mock("@/lib/session", () => session);
vi.mock("@/components/LogoutButton", () => ({ default: () => <button>Se déconnecter</button> }));
vi.mock("./backoffice.css", () => ({}));

import AppLayout from "./layout";

afterEach(() => { cleanup(); vi.clearAllMocks(); });

it("sans session, laisse la page décider de la redirection (le lien profond est conservé)", async () => {
  session.getUser.mockResolvedValue(null);
  render(await AppLayout({ children: <p>contenu</p> }));
  expect(session.requireUser).not.toHaveBeenCalled();
  expect(screen.getByText("contenu")).toBeTruthy();
  expect(screen.queryByText("Se déconnecter")).toBeNull();
});

it("avec session, affiche la barre du compte", async () => {
  session.getUser.mockResolvedValue({ id: 1, email: "moi@ex.fr" });
  render(await AppLayout({ children: <p>contenu</p> }));
  expect(screen.getByText("moi@ex.fr")).toBeTruthy();
  expect(screen.getByText("Se déconnecter")).toBeTruthy();
});
