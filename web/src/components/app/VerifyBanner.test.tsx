import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";

const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
import VerifyBanner from "./VerifyBanner";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

it("annonce l'adresse et renvoie le lien", async () => {
  const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", fetchMock);
  render(<NextIntlClientProvider locale="fr" messages={fr}><VerifyBanner email="moi@ex.fr" /></NextIntlClientProvider>);
  expect(screen.getByRole("status").textContent).toContain("moi@ex.fr");
  fireEvent.click(screen.getByRole("button", { name: "Renvoyer le lien" }));
  await waitFor(() => expect(toast.success).toHaveBeenCalledWith("Lien envoyé. Pense à regarder dans les courriers indésirables."));
  expect(fetchMock).toHaveBeenCalledWith("/backend/auth/verify/resend", expect.objectContaining({ method: "POST" }));
});

it("trop de demandes", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 429 })));
  render(<NextIntlClientProvider locale="fr" messages={fr}><VerifyBanner email="moi@ex.fr" /></NextIntlClientProvider>);
  fireEvent.click(screen.getByRole("button", { name: "Renvoyer le lien" }));
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith("Trop de tentatives, réessaie dans quelques minutes"));
});
