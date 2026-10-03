import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
const nav = vi.hoisted(() => ({ go: vi.fn() }));
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof import("@/lib/api")>()), navigation: nav }));

import DeleteAccountForm from "./DeleteAccountForm";
import NotificationsForm from "./NotificationsForm";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });
const wrap = (ui: React.ReactNode) => render(<NextIntlClientProvider locale="fr" messages={fr}>{ui}</NextIntlClientProvider>);

it("notifications : enregistre le choix, revient en arrière en cas d'erreur", async () => {
  const fetchMock = vi.fn(async () => new Response("{}", { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
  wrap(<NotificationsForm initial />);
  const sw = screen.getByRole("switch", { name: "Clips prêts" });
  await waitFor(() => expect(sw.hasAttribute("disabled")).toBe(false));
  fireEvent.click(sw);
  await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Préférence enregistrée"));
  expect(fetchMock).toHaveBeenCalledWith("/backend/me", expect.objectContaining({
    method: "PATCH", body: JSON.stringify({ notify_clips_ready: false }) }));
  fetchMock.mockResolvedValueOnce(new Response("{}", { status: 500 }));
  fireEvent.click(sw);
  await waitFor(() => expect(toast.error).toHaveBeenCalled());
  expect(sw.getAttribute("aria-checked")).toBe("false");
});

it("suppression : mot de passe exigé, erreurs, puis retour à l'accueil", async () => {
  const fetchMock = vi.fn(async () => new Response(JSON.stringify({ detail: "Mot de passe incorrect" }), { status: 400 }));
  vi.stubGlobal("fetch", fetchMock);
  wrap(<DeleteAccountForm />);
  const button = screen.getByRole("button", { name: "Supprimer définitivement mon compte" });
  expect(button.hasAttribute("disabled")).toBe(true);
  fireEvent.change(screen.getByLabelText("Mot de passe"), { target: { value: "mauvais!!" } });
  await waitFor(() => expect(button.hasAttribute("disabled")).toBe(false));
  fireEvent.click(button);
  await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Mot de passe incorrect"));
  fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ detail: { code: "videos_processing" } }), { status: 409 }));
  fireEvent.click(button);
  await waitFor(() => expect(screen.getByRole("alert").textContent)
    .toBe("Attends la fin du traitement de tes vidéos avant de supprimer ton compte."));
  fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));
  fireEvent.click(button);
  await waitFor(() => expect(nav.go).toHaveBeenCalledWith("/fr"));
  expect(fetchMock).toHaveBeenLastCalledWith("/backend/me", expect.objectContaining({
    method: "DELETE", body: JSON.stringify({ password: "mauvais!!" }) }));
});
