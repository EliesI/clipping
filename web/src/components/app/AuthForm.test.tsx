import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";
import en from "../../../messages/en.json";

const toast = vi.hoisted(() => ({ error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children }: { href: { pathname: string; query?: Record<string, string> }; children: React.ReactNode }) =>
    <a href={`${href.pathname}?${new URLSearchParams(href.query)}`}>{children}</a>,
}));

import AuthForm from "./AuthForm";

function clearLocaleCookie() { document.cookie = "NEXT_LOCALE=; path=/; max-age=0"; }
beforeEach(clearLocaleCookie);
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); clearLocaleCookie(); });

function renderForm(props: Partial<React.ComponentProps<typeof AuthForm>> = {}, locale: "fr" | "en" = "fr") {
  return render(
    <NextIntlClientProvider locale={locale} messages={locale === "fr" ? fr : en}>
      <AuthForm mode="login" suite={`/${locale}/app`} onDone={vi.fn()} {...props} />
    </NextIntlClientProvider>);
}

function fill(email: string, password: string, labels = ["E-mail", "Mot de passe"]) {
  fireEvent.change(screen.getByLabelText(labels[0]), { target: { value: email } });
  fireEvent.change(screen.getByLabelText(labels[1]), { target: { value: password } });
  fireEvent.click(screen.getByRole("button"));
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("AuthForm", () => {
  it("refuse un mot de passe court sans appeler l'API", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    renderForm({ mode: "signup" });
    fill("a@b.fr", "court");
    await waitFor(() => expect(screen.getByText("Mot de passe trop court (8 caractères minimum)")).toBeTruthy());
    expect(screen.getByLabelText("Mot de passe").getAttribute("aria-invalid")).toBe("true");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("refuse un e-mail invalide ou trop long", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    renderForm();
    fill("pas-un-mail", "motdepasse");
    await waitFor(() => expect(screen.getByText("E-mail invalide")).toBeTruthy());
    fill(`${"a".repeat(250)}@b.fr`, "motdepasse");
    await waitFor(() => expect(screen.getByText("E-mail trop long (254 caractères maximum)")).toBeTruthy());
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([[409, "Cet e-mail est déjà utilisé"], [401, "E-mail ou mot de passe incorrect"],
           [429, "Trop de tentatives, réessaie dans quelques minutes"], [500, "Erreur, réessaie dans un instant"]])(
    "erreur %i : message sous le formulaire et notification", async (status, message) => {
      vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({}, status)));
      renderForm();
      fill("a@b.fr", "motdepasse");
      await waitFor(() => expect(screen.getByRole("alert").textContent).toBe(message));
      expect(toast.error).toHaveBeenCalledWith(message);
    });

  it("API injoignable", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("réseau")));
    renderForm();
    fill("a@b.fr", "motdepasse");
    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Service injoignable, réessaie dans un instant"));
  });

  it("libellés anglais", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(json({}, 401)));
    renderForm({}, "en");
    expect(screen.getByRole("button").textContent).toBe("Sign in");
    fill("a@b.fr", "motdepasse", ["Email", "Password"]);
    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Incorrect email or password"));
  });

  it("inscription : appelle l'API, enregistre la langue du compte puis navigue vers la suite", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json({}, 201));
    vi.stubGlobal("fetch", fetchMock);
    const onDone = vi.fn();
    renderForm({ mode: "signup", suite: "/en/app/clips/2", onDone }, "en");
    fill(" Moi@Ex.fr ", "motdepasse", ["Email", "Password"]);
    await waitFor(() => expect(onDone).toHaveBeenCalledWith("/en/app/clips/2"));
    expect(fetchMock).toHaveBeenCalledWith("/backend/auth/signup", expect.objectContaining({
      method: "POST", body: JSON.stringify({ email: "moi@ex.fr", password: "motdepasse" }) }));
    expect(fetchMock).toHaveBeenCalledWith("/backend/me", expect.objectContaining({
      method: "PATCH", body: JSON.stringify({ locale: "en" }) }));
  });

  it("connexion sans cookie de langue : applique la langue du compte", async () => {
    const fetchMock = vi.fn(async (url: string) =>
      url === "/backend/me" ? json({ id: 1, email: "a@b.fr", locale: "en" }) : json({}, 200));
    vi.stubGlobal("fetch", fetchMock);
    const onDone = vi.fn();
    renderForm({ suite: "/fr/app/clips/3", onDone });
    fill("a@b.fr", "motdepasse");
    await waitFor(() => expect(onDone).toHaveBeenCalledWith("/en/app/clips/3"));
    expect(document.cookie).toContain("NEXT_LOCALE=en");
  });

  it("connexion avec cookie de langue : garde la langue choisie", async () => {
    document.cookie = "NEXT_LOCALE=fr; path=/";
    const fetchMock = vi.fn(async (url: string) =>
      url === "/backend/me" ? json({ id: 1, email: "a@b.fr", locale: "en" }) : json({}, 200));
    vi.stubGlobal("fetch", fetchMock);
    const onDone = vi.fn();
    renderForm({ suite: "/fr/app", onDone });
    fill("a@b.fr", "motdepasse");
    await waitFor(() => expect(onDone).toHaveBeenCalledWith("/fr/app"));
    expect(fetchMock).not.toHaveBeenCalledWith("/backend/me", expect.anything());
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("lien vers l'inscription en gardant la suite", () => {
    renderForm({ suite: "/fr/app/clips/3" });
    expect(screen.getByRole("link", { name: "Créer un compte" }).getAttribute("href"))
      .toBe("/inscription?suite=%2Ffr%2Fapp%2Fclips%2F3");
  });
});
