import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";

vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));

import ConfirmEmail from "./ConfirmEmail";
import ForgotPasswordForm from "./ForgotPasswordForm";
import ResetPasswordForm from "./ResetPasswordForm";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const wrap = (ui: React.ReactNode) => render(<NextIntlClientProvider locale="fr" messages={fr}>{ui}</NextIntlClientProvider>);
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("mot de passe oublié", () => {
  it("même message que le compte existe ou non", async () => {
    const fetchMock = vi.fn(async () => json({ sent: true }, 202));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<ForgotPasswordForm />);
    await waitFor(() => expect(screen.getByRole("button", { name: "Envoyer le lien" }).hasAttribute("disabled")).toBe(false));
    fireEvent.change(screen.getByLabelText("E-mail"), { target: { value: "Moi@Ex.fr" } });
    fireEvent.click(screen.getByRole("button", { name: "Envoyer le lien" }));
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("Si un compte existe"));
    expect(fetchMock).toHaveBeenCalledWith("/backend/auth/password/forgot", expect.objectContaining({
      method: "POST", body: JSON.stringify({ email: "moi@ex.fr" }) }));
  });
});

describe("nouveau mot de passe", () => {
  it("envoie le jeton, puis propose la connexion", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<ResetPasswordForm token="jeton-123" />);
    await waitFor(() => expect(screen.getByRole("button", { name: "Enregistrer le mot de passe" }).hasAttribute("disabled")).toBe(false));
    fireEvent.change(screen.getByLabelText("Nouveau mot de passe"), { target: { value: "nouveaumdp" } });
    fireEvent.change(screen.getByLabelText("Confirmer le mot de passe"), { target: { value: "nouveaumdp" } });
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer le mot de passe" }));
    await waitFor(() => expect(screen.getByRole("link", { name: "Se connecter" })).toBeTruthy());
    expect(fetchMock).toHaveBeenCalledWith("/backend/auth/password/reset", expect.objectContaining({
      body: JSON.stringify({ token: "jeton-123", new_password: "nouveaumdp" }) }));
  });

  it.each([["invalid_token", "Ce lien n'est plus valable"], ["expired_token", "Ce lien a expiré"]])(
    "lien refusé (%s) : message et lien vers une nouvelle demande", async (code, text) => {
      vi.stubGlobal("fetch", vi.fn(async () => json({ detail: { code } }, 400)));
      wrap(<ResetPasswordForm token="x" />);
      await waitFor(() => expect(screen.getByRole("button", { name: "Enregistrer le mot de passe" }).hasAttribute("disabled")).toBe(false));
      fireEvent.change(screen.getByLabelText("Nouveau mot de passe"), { target: { value: "nouveaumdp" } });
      fireEvent.change(screen.getByLabelText("Confirmer le mot de passe"), { target: { value: "nouveaumdp" } });
      fireEvent.click(screen.getByRole("button", { name: "Enregistrer le mot de passe" }));
      await waitFor(() => expect(screen.getByRole("alert").textContent).toContain(text));
      expect(screen.getByRole("link", { name: "Demander un nouveau lien" }).getAttribute("href")).toBe("/mot-de-passe-oublie");
    });
});

describe("confirmation d'adresse", () => {
  it("confirme une seule fois au chargement", async () => {
    const fetchMock = vi.fn(async () => json({ verified: true }));
    vi.stubGlobal("fetch", fetchMock);
    const { container } = wrap(<ConfirmEmail token="jeton-123" />);
    await waitFor(() => expect(container.querySelector("[data-state='done']")).not.toBeNull());
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("link", { name: "Aller au tableau de bord" }).getAttribute("href")).toBe("/app");
  });

  it("lien expiré", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ detail: { code: "expired_token" } }, 400)));
    const { container } = wrap(<ConfirmEmail token="x" />);
    await waitFor(() => expect(container.querySelector("[data-state='error']")).not.toBeNull());
    expect(screen.getByRole("alert").textContent).toContain("Ce lien a expiré");
  });
});
