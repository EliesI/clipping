import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";

const toast = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
const router = vi.hoisted(() => ({ refresh: vi.fn(), push: vi.fn() }));
vi.mock("@/i18n/navigation", () => ({
  useRouter: () => router,
  Link: ({ children, href }: { children: React.ReactNode; href: unknown }) => <a href={JSON.stringify(href)}>{children}</a>,
}));
const videos = vi.hoisted(() => ({ probeUrl: vi.fn(), uploadFile: vi.fn(), addVideo: vi.fn(), fetchQuote: vi.fn(),
  fetchProfiles: vi.fn(async () => ["default", "twitch"]) }));
vi.mock("@/lib/videos", async (orig) => ({ ...(await orig<typeof import("@/lib/videos")>()), ...videos }));
const billing = vi.hoisted(() => ({ fetchBalance: vi.fn() }));
vi.mock("@/lib/billing", async (orig) => ({ ...(await orig<typeof import("@/lib/billing")>()), ...billing }));

import { AddVideoError } from "@/lib/videos";
import AddVideoDialog from "./AddVideoDialog";

afterEach(() => { cleanup(); vi.clearAllMocks(); });
const onOpenChange = vi.fn();
const view = () => render(
  <NextIntlClientProvider locale="fr" messages={fr}><AddVideoDialog open onOpenChange={onOpenChange} /></NextIntlClientProvider>);
const PROBE = { url: "https://www.twitch.tv/videos/1", title: "Rediff", channel: "streamer", duration_s: 600.4,
                thumbnail: null, profile: "twitch", max_clip_s: 90 };

it("passage court : un clip, 6 crédits, solde après, ajout", async () => {
  billing.fetchBalance.mockResolvedValue({ monthly: 20, pack: 0, total: 20, unlimited: false });
  videos.probeUrl.mockResolvedValue(PROBE);
  videos.addVideo.mockResolvedValue({ id: 9, state: "queued", title: "Rediff", existing: false, credits_reserved: 6, mode: "direct" });
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://www.twitch.tv/videos/1" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(await screen.findByText("Rediff")).toBeTruthy();
  expect((screen.getByLabelText("Profil") as HTMLSelectElement).value).toBe("twitch");
  expect((screen.getByLabelText("Fin") as HTMLInputElement).value).toBe("00:10:00");
  fireEvent.change(screen.getByLabelText("Début"), { target: { value: "00:01:00" } });
  fireEvent.change(screen.getByLabelText("Fin"), { target: { value: "00:02:00" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(screen.getByText("6 crédits")).toBeTruthy();
  expect(screen.getByTestId("balance-after").textContent).toBe("14");
  fireEvent.click(screen.getByRole("button", { name: "Ajouter la vidéo" }));
  await waitFor(() => expect(videos.addVideo).toHaveBeenCalledWith({
    url: "https://www.twitch.tv/videos/1", profile: "twitch", kind: "auto", start_s: 60, end_s: 120 }));
  expect(toast.success).toHaveBeenCalledWith("Vidéo ajoutée : tes clips arriveront d'ici quelques minutes.");
  expect(router.refresh).toHaveBeenCalled();
  expect(onOpenChange).toHaveBeenCalledWith(false);
});

it("vidéo entière plus longue qu'un clip : recherche des moments puis écran de choix", async () => {
  billing.fetchBalance.mockResolvedValue({ monthly: 20, pack: 0, total: 20, unlimited: false });
  videos.probeUrl.mockResolvedValue(PROBE);
  videos.fetchQuote.mockResolvedValue({ included_s: 0, credits: 5, clip_credits: 6, left_s: 0 });
  videos.addVideo.mockResolvedValue({ id: 9, state: "preanalyzing", title: "Rediff", existing: false, credits_reserved: 5, mode: "choose" });
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://x.y/v" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await screen.findByText("Rediff");
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(await screen.findByText("5 crédits")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Trouver les moments" }));
  await waitFor(() => expect(videos.addVideo).toHaveBeenCalledWith({ url: PROBE.url, profile: "twitch", kind: "auto" }));
  expect(router.push).toHaveBeenCalledWith({ pathname: "/app/videos/[id]/moments", params: { id: 9 } });
});

it("solde insuffisant : bouton désactivé, liens vers les formules et les packs", async () => {
  billing.fetchBalance.mockResolvedValue({ monthly: 0, pack: 3, total: 3, unlimited: false });
  videos.probeUrl.mockResolvedValue(PROBE);
  videos.fetchQuote.mockResolvedValue({ included_s: 0, credits: 5, clip_credits: 6, left_s: 0 });
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://x.y/v" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await screen.findByText("Rediff");
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(await screen.findByText("Solde insuffisant : il te manque 2 crédits.")).toBeTruthy();
  expect((screen.getByRole("button", { name: "Trouver les moments" }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByRole("link", { name: "Voir les formules" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Acheter des crédits" })).toBeTruthy();
});

it("compte sans limite : rien de débité, recherche possible", async () => {
  billing.fetchBalance.mockResolvedValue({ monthly: 0, pack: 0, total: 0, unlimited: true });
  videos.probeUrl.mockResolvedValue(PROBE);
  videos.fetchQuote.mockResolvedValue({ included_s: 600, credits: 0, clip_credits: 6, left_s: null });
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://x.y/v" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await screen.findByText("Rediff");
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(screen.getByText("Compte sans limite : rien ne sera débité.")).toBeTruthy();
  await waitFor(() => expect((screen.getByRole("button", { name: "Trouver les moments" }) as HTMLButtonElement).disabled).toBe(false));
});

it("plage invalide : message, pas d'étape suivante ; erreur d'aperçu traduite", async () => {
  billing.fetchBalance.mockResolvedValue({ monthly: 20, pack: 0, total: 20, unlimited: false });
  videos.probeUrl.mockRejectedValueOnce(new AddVideoError("private")).mockResolvedValue(PROBE);
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://x.y/v" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect((await screen.findByRole("alert")).textContent).toBe("Cette vidéo est privée : rends-la publique ou envoie le fichier.");
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await screen.findByText("Rediff");
  fireEvent.change(screen.getByLabelText("Fin"), { target: { value: "00:00:05" } });
  expect(screen.getByRole("alert").textContent).toBe("La plage doit commencer avant sa fin et durer au moins 10 secondes.");
  expect((screen.getByRole("button", { name: "Continuer" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Fin"), { target: { value: "dix" } });
  expect(screen.getByRole("alert").textContent).toBe("Format attendu : hh:mm:ss.");
});

it("fichier : progression de l'envoi puis aperçu", async () => {
  billing.fetchBalance.mockResolvedValue({ monthly: 20, pack: 0, total: 20, unlimited: false });
  let report: (f: number) => void = () => {};
  let finish: (v: unknown) => void = () => {};
  videos.uploadFile.mockImplementation((_file: File, onProgress: (f: number) => void) => {
    report = onProgress;
    return new Promise((resolve) => { finish = resolve; });
  });
  view();
  fireEvent.mouseDown(screen.getByRole("tab", { name: "Fichier" }), { button: 0 });   // Radix active un onglet au mousedown
  const file = new File(["x"], "talk.mp4", { type: "video/mp4" });
  fireEvent.change(screen.getByLabelText("Fichier vidéo"), { target: { files: [file] } });
  await waitFor(() => expect(videos.uploadFile).toHaveBeenCalled());
  report(0.42);
  expect((await screen.findByRole("progressbar")).getAttribute("aria-valuenow")).toBe("42");
  finish({ upload_id: "a.mp4", filename: "talk.mp4", duration_s: 12 });
  expect(await screen.findByText("talk.mp4")).toBeTruthy();
  expect((screen.getByLabelText("Fin") as HTMLInputElement).value).toBe("00:00:12");
});

it("rediff réservée aux abonnés : message clair et bascule sur l'envoi du fichier", async () => {
  billing.fetchBalance.mockResolvedValue({ monthly: 20, pack: 0, total: 20, unlimited: false });
  videos.probeUrl.mockRejectedValue(new AddVideoError("sub_only"));
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://www.twitch.tv/videos/2" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect((await screen.findByRole("alert")).textContent).toContain("réservée aux abonnés");
  expect(screen.getByRole("tab", { name: "Fichier" }).getAttribute("aria-selected")).toBe("true");
  expect(screen.getByText(/Producteur vidéo/)).toBeTruthy();
});
