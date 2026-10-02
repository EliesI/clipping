import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import AuthForm from "./AuthForm";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function fill(email: string, password: string) {
  fireEvent.change(screen.getByLabelText("E-mail"), { target: { value: email } });
  fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: password } });
  fireEvent.click(screen.getByRole("button"));
}

describe("AuthForm", () => {
  it("refuse un mot de passe court sans appeler l'API", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(<AuthForm mode="signup" suite="/app" />);
    fill("a@b.fr", "court");
    expect(screen.getByRole("alert").textContent).toBe("Mot de passe trop court (8 caractères minimum)");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([[409, "Cet e-mail est déjà utilisé"], [401, "E-mail ou mot de passe incorrect"],
           [429, "Trop de tentatives, réessaie dans quelques minutes"]])(
    "affiche le message de l'erreur %i", async (status, message) => {
      vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status })));
      render(<AuthForm mode="login" suite="/app" />);
      fill("a@b.fr", "motdepasse");
      await waitFor(() => expect(screen.getByRole("alert").textContent).toBe(message));
    });

  it("appelle l'API puis navigue vers la suite", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    const onDone = vi.fn();
    render(<AuthForm mode="signup" suite="/app/clips/2" onDone={onDone} />);
    fill(" Moi@Ex.fr ", "motdepasse");
    await waitFor(() => expect(onDone).toHaveBeenCalledWith("/app/clips/2"));
    expect(fetchMock).toHaveBeenCalledWith("/backend/auth/signup", expect.objectContaining({
      method: "POST", body: JSON.stringify({ email: "moi@ex.fr", password: "motdepasse" }) }));
  });
});
