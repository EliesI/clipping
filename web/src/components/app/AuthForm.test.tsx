import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";
import en from "../../../messages/en.json";

const toast = vi.hoisted(() => ({ error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children, className }: { href: string | { pathname: string; query?: Record<string, string> }; children: React.ReactNode; className?: string }) =>
    <a href={typeof href === "string" ? href : `${href.pathname}?${new URLSearchParams(href.query)}`} className={className}>{children}</a>,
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

function fill(email: string, password: string, labels = ["E-mail", "Mot de passe"], skipTerms = false) {
  fireEvent.change(screen.getByLabelText(labels[0]), { target: { value: email } });
  fireEvent.change(screen.getByLabelText(labels[1]), { target: { value: password } });
  const confirm = screen.queryByLabelText(/^(Confirmer le mot de passe|Confirm password)$/);
  if (confirm) fireEvent.change(confirm, { target: { value: password } });
  const terms = screen.queryByRole("checkbox");
  if (terms && !skipTerms) fireEvent.click(terms);
  fireEvent.click(screen.getByRole("button"));
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("AuthForm", () => {
  it("inscription : refuse des mots de passe différents sans appeler l'API", async () => {
    const f = vi.fn();
    vi.stubGlobal("fetch", f);
    renderForm({ mode: "signup" });
    fireEvent.change(screen.getByLabelText("E-mail"), { target: { value: "a@b.fr" } });
    fireEvent.change(screen.getByLabelText("Pseudo"), { target: { value: "moi_42" } });
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "motdepasse" } });
    fireEvent.change(screen.getByLabelText("Confirmer le mot de passe"), { target: { value: "autrechose" } });
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Créer mon compte" }));
    await waitFor(() => expect(screen.getByText("Les mots de passe ne correspondent pas")).toBeTruthy());
    expect(f).not.toHaveBeenCalled();
  });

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

  it.each([[401, "E-mail ou mot de passe incorrect"],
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

  it("inscription : envoie pseudo, CGU et langue (sans PATCH /me) puis navigue vers la suite", async () => {
    const fetchMock = vi.fn(async (url: string) =>
      url.includes("username-available") ? json({ available: true, reason: null }) : json({}, 201));
    vi.stubGlobal("fetch", fetchMock);
    const onDone = vi.fn();
    renderForm({ mode: "signup", suite: "/en/app/clips/2", onDone }, "en");
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "@Moi_42" } });
    fill(" Moi@Ex.fr ", "motdepasse", ["Email", "Password"]);
    await waitFor(() => expect(onDone).toHaveBeenCalledWith("/en/app/clips/2"));
    expect(fetchMock).toHaveBeenCalledWith("/backend/auth/signup", expect.objectContaining({
      method: "POST", body: JSON.stringify({ email: "moi@ex.fr", password: "motdepasse", username: "moi_42",
        accept_terms: true, locale: "en" }) }));
    expect(fetchMock).not.toHaveBeenCalledWith("/backend/me", expect.anything());
  });

  it("inscription : case CGU obligatoire, liens vers les CGU et la confidentialité", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    renderForm({ mode: "signup" });
    fireEvent.change(screen.getByLabelText("E-mail"), { target: { value: "a@b.fr" } });
    fireEvent.change(screen.getByLabelText("Pseudo"), { target: { value: "pseudo" } });
    fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "motdepasse" } });
    fireEvent.click(screen.getByRole("button", { name: "Créer mon compte" }));
    await waitFor(() => expect(screen.getByText("Accepte les CGU/CGV pour créer ton compte")).toBeTruthy());
    expect(fetchMock).not.toHaveBeenCalledWith("/backend/auth/signup", expect.anything());
    expect(screen.getByRole("link", { name: "CGU/CGV" }).getAttribute("href")).toContain("/cgv");
    expect(screen.getByRole("link", { name: "politique de confidentialité" }).getAttribute("href")).toContain("/confidentialite");
  });

  it("connexion : lien « Mot de passe oublié ? »", () => {
    renderForm();
    expect(screen.getByRole("link", { name: "Mot de passe oublié ?" }).getAttribute("href")).toContain("/mot-de-passe-oublie");
    expect(screen.queryByRole("checkbox")).toBeNull();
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

  it("le lien vers l'autre écran a une cible de 40 px sous 768 px", () => {
    renderForm();
    expect(screen.getByRole("link", { name: "Créer un compte" }).className).toMatch(/min-h-10/);
  });

  it("sécurité : formulaire en POST, bouton désactivé avant l'hydratation (jamais d'identifiants dans l'URL)", () => {
    for (const mode of ["login", "signup"] as const) {
      const html = renderToString(
        <NextIntlClientProvider locale="fr" messages={fr}>
          <AuthForm mode={mode} suite="/fr/app" onDone={vi.fn()} />
        </NextIntlClientProvider>);
      const doc = new DOMParser().parseFromString(html, "text/html");
      const form = doc.querySelector("form")!;
      expect(form.getAttribute("method")).toBe("post");
      expect(form.hasAttribute("action")).toBe(false); // envoi natif : vers la page elle-même, corps de requête
      expect(doc.querySelector('button[type="submit"]')!.hasAttribute("disabled")).toBe(true);
      expect(doc.querySelector('input[name="password"]')).toBeTruthy();
    }
    // une fois hydraté, le bouton est actif et l'envoi passe par fetch
    renderForm();
    expect(screen.getByRole("button", { name: "Se connecter" }).hasAttribute("disabled")).toBe(false);
    expect(screen.getByRole("button").closest("form")!.getAttribute("method")).toBe("post");
  });

  it("connexion : pas de champ pseudo", () => {
    renderForm();
    expect(screen.queryByLabelText("Pseudo")).toBeNull();
  });

  it("inscription : pseudo obligatoire et au bon format, sans appeler l'API d'inscription", async () => {
    const fetchMock = vi.fn(async () => json({ available: false, reason: "invalid" }));
    vi.stubGlobal("fetch", fetchMock);
    renderForm({ mode: "signup" });
    fill("a@b.fr", "motdepasse");
    await waitFor(() => expect(screen.getByLabelText("Pseudo").getAttribute("aria-invalid")).toBe("true"));
    expect(screen.getByText(/3 à 24 caractères : lettres minuscules/).textContent).toContain("pas au début");
    fireEvent.change(screen.getByLabelText("Pseudo"), { target: { value: "a__b" } });
    fireEvent.click(screen.getByRole("button"));
    await new Promise((r) => setTimeout(r, 50));
    expect(fetchMock).not.toHaveBeenCalledWith("/backend/auth/signup", expect.anything());
  });

  it("inscription : saisie du pseudo en minuscules, sans @", () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ available: true, reason: null })));
    renderForm({ mode: "signup" });
    const input = screen.getByLabelText("Pseudo") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "@Elies H" } });
    expect(input.value).toBe("eliesh");
    expect(input.closest("[data-slot=field]")!.textContent).toContain("@");
  });

  it.each([
    [{ available: true, reason: null }, "@moi est disponible"],
    [{ available: false, reason: "taken" }, "Ce pseudo est déjà pris"],
    [{ available: false, reason: "reserved" }, "Ce pseudo est réservé"],
  ])("inscription : disponibilité vérifiée ~400 ms après la frappe (%j)", async (body, message) => {
    const fetchMock = vi.fn(async () => json(body));
    vi.stubGlobal("fetch", fetchMock);
    renderForm({ mode: "signup" });
    const input = screen.getByLabelText("Pseudo");
    fireEvent.change(input, { target: { value: "mo" } });
    fireEvent.change(input, { target: { value: "moi" } });
    expect(screen.getByText("Vérification…")).toBeTruthy();
    await new Promise((r) => setTimeout(r, 250));
    expect(fetchMock).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.getByText(message)).toBeTruthy());
    // une seule vérification, pour la dernière saisie
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith("/backend/auth/username-available?username=moi", expect.anything());
  });

  it("inscription : format invalide signalé sans appeler l'API", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    renderForm({ mode: "signup" });
    fireEvent.change(screen.getByLabelText("Pseudo"), { target: { value: "ab_" } });
    await waitFor(() => expect(screen.getByText(/pas au début, à la fin/)).toBeTruthy(), { timeout: 1500 });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    [409, { detail: { code: "username_taken" } }, "Ce pseudo est déjà pris", true],
    [409, { detail: { code: "email_taken" } }, "Cet e-mail est déjà utilisé", false],
    [422, { detail: [{ loc: ["body", "username"], msg: "pseudo invalide ou réservé" }] }, "Ce pseudo est invalide ou réservé", true],
    [422, { detail: [{ loc: ["body", "password"], msg: "refusé" }] }, "Ce mot de passe n'est pas accepté", false],
    [422, { detail: [{ loc: ["body", "email"], msg: "refusé" }] }, "E-mail invalide", false],
    [422, { detail: [{ msg: "inconnu" }] }, "Erreur, réessaie dans un instant", false],
  ])("inscription : erreur %i %j → message traduit", async (status, body, message, onUsername) => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) =>
      url.includes("username-available") ? json({ available: true, reason: null }) : json(body, status)));
    renderForm({ mode: "signup" });
    fireEvent.change(screen.getByLabelText("Pseudo"), { target: { value: "moi" } });
    fill("a@b.fr", "motdepasse");
    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe(message));
    expect(toast.error).toHaveBeenCalledWith(message);
    expect(screen.getByLabelText("Pseudo").getAttribute("aria-invalid") === "true").toBe(onUsername);
  });
});
