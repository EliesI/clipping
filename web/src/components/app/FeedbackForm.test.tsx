import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";

const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

import FeedbackForm from "./FeedbackForm";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); sessionStorage.clear(); });

const view = () => render(
  <NextIntlClientProvider locale="fr" messages={fr}><FeedbackForm page="/fr/app/clips" /></NextIntlClientProvider>);
const write = (v: string) => fireEvent.change(screen.getByLabelText("Ton message"), { target: { value: v } });
const send = () => fireEvent.click(screen.getByRole("button", { name: "Envoyer" }));

it("message trop court : erreur sans appel", async () => {
  const fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
  view();
  write("court");
  send();
  await waitFor(() => expect(screen.getByText("Message trop court (10 caractères minimum)")).toBeTruthy());
  expect(fetchMock).not.toHaveBeenCalled();
});

it("compteur de caractères", () => {
  view();
  write("bonjour");
  expect(screen.getByText("7 / 2000")).toBeTruthy();
});

it("succès : envoie type, message et page, puis vide le formulaire", async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 201 }));
  vi.stubGlobal("fetch", fetchMock);
  view();
  write("Le bouton ne répond pas");
  send();
  await waitFor(() => expect(toast.success).toHaveBeenCalled());
  expect(fetchMock).toHaveBeenCalledWith("/backend/feedback", expect.objectContaining({
    method: "POST", body: JSON.stringify({ kind: "bug", message: "Le bouton ne répond pas", page: "/fr/app/clips" }) }));
  expect((screen.getByLabelText("Ton message") as HTMLTextAreaElement).value).toBe("");
});

it("type idée", async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 201 }));
  vi.stubGlobal("fetch", fetchMock);
  view();
  fireEvent.click(screen.getByRole("radio", { name: "Suggérer une idée" }));
  write("Ajouter un mode sombre fixe");
  send();
  await waitFor(() => expect(fetchMock).toHaveBeenCalled());
  expect(JSON.parse(fetchMock.mock.calls[0][1].body).kind).toBe("idea");
});

it("sécurité : formulaire en POST, bouton désactivé avant l'hydratation", () => {
  const html = renderToString(
    <NextIntlClientProvider locale="fr" messages={fr}><FeedbackForm page="/fr/app/help" /></NextIntlClientProvider>);
  const doc = new DOMParser().parseFromString(html, "text/html");
  expect(doc.querySelector("form")!.getAttribute("method")).toBe("post");
  expect(doc.querySelector('button[type="submit"]')!.hasAttribute("disabled")).toBe(true);
  view();
  expect(screen.getByRole("button", { name: "Envoyer" }).hasAttribute("disabled")).toBe(false);
});

it("page concernée : la page du backoffice visitée juste avant (navigation client, sans referrer)", async () => {
  sessionStorage.setItem("clipy:previous-page", "/fr/app/clips/7");
  const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 201 }));
  vi.stubGlobal("fetch", fetchMock);
  view();
  write("Le bouton ne répond pas");
  send();
  await waitFor(() => expect(fetchMock).toHaveBeenCalled());
  expect(JSON.parse(fetchMock.mock.calls[0][1].body).page).toBe("/fr/app/clips/7");

});
