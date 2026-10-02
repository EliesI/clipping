import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";

const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

import PasswordForm from "./PasswordForm";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

function fill(current: string, next: string, confirm: string) {
  render(<NextIntlClientProvider locale="fr" messages={fr}><PasswordForm /></NextIntlClientProvider>);
  fireEvent.change(screen.getByLabelText("Mot de passe actuel"), { target: { value: current } });
  fireEvent.change(screen.getByLabelText("Nouveau mot de passe"), { target: { value: next } });
  fireEvent.change(screen.getByLabelText("Confirmer le nouveau mot de passe"), { target: { value: confirm } });
  fireEvent.click(screen.getByRole("button", { name: "Changer le mot de passe" }));
}

it("nouveau ≠ confirmation : message sans appel réseau", async () => {
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  fill("ancien-mdp", "nouveau-mdp-1", "nouveau-mdp-2");
  await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Les deux mots de passe ne correspondent pas"));
  expect(fetchMock).not.toHaveBeenCalled();
});

it("succès 204 : notification et champs vidés", async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", fetchMock);
  fill("ancien-mdp", "nouveau-mdp-1", "nouveau-mdp-1");
  await waitFor(() => expect(toast.success).toHaveBeenCalled());
  expect(fetchMock).toHaveBeenCalledWith("/backend/auth/password", expect.objectContaining({
    method: "POST", body: JSON.stringify({ current_password: "ancien-mdp", new_password: "nouveau-mdp-1" }) }));
  expect((screen.getByLabelText("Mot de passe actuel") as HTMLInputElement).value).toBe("");
  expect((screen.getByLabelText("Nouveau mot de passe") as HTMLInputElement).value).toBe("");
});

it.each([400, 401])("%s : mot de passe actuel incorrect, traduit", async (status) => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status })));
  fill("faux-mdp", "nouveau-mdp-1", "nouveau-mdp-1");
  await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Mot de passe actuel incorrect"));
  expect(toast.success).not.toHaveBeenCalled();
});

it("429 : trop de tentatives", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 429 })));
  fill("faux-mdp", "nouveau-mdp-1", "nouveau-mdp-1");
  await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Trop de tentatives, réessaie dans quelques minutes"));
});
