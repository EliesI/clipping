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
const pot = (total: number) => ({ monthly: total, pack: 0, total, quota: total });
/** Solde : `hours` en minutes d'analyse, `clips` en clips. */
const balance = (minutes: number, clips: number, unlimited = false) => ({ unlimited, minutes: pot(minutes), clips: pot(clips) });
const PROBE = { url: "https://www.twitch.tv/videos/1", title: "Rediff", channel: "streamer", duration_s: 600.4,
                thumbnail: null, profile: "twitch", max_clip_s: 90 };

it("passage court : 1 clip, clips restants, ajout", async () => {
  billing.fetchBalance.mockResolvedValue(balance(240, 20));
  videos.probeUrl.mockResolvedValue(PROBE);
  videos.addVideo.mockResolvedValue({ id: 9, state: "queued", title: "Rediff", existing: false, credits_reserved: 1, mode: "direct" });
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://www.twitch.tv/videos/1" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(await screen.findByText("Rediff")).toBeTruthy();
  expect((screen.getByLabelText("Profil") as HTMLSelectElement).value).toBe("twitch");
  expect((screen.getByLabelText("Fin") as HTMLInputElement).value).toBe("00:10:00");
  fireEvent.change(screen.getByLabelText("Début"), { target: { value: "00:01:00" } });
  fireEvent.change(screen.getByLabelText("Fin"), { target: { value: "00:02:00" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(screen.getByTestId("cost").textContent).toBe("1 clip");
  expect(screen.getByTestId("balance-after").textContent).toBe("19 clips");
  fireEvent.click(screen.getByRole("button", { name: "Ajouter la vidéo" }));
  await waitFor(() => expect(videos.addVideo).toHaveBeenCalledWith({
    url: "https://www.twitch.tv/videos/1", profile: "twitch", kind: "auto", start_s: 60, end_s: 120 }));
  expect(toast.success).toHaveBeenCalledWith("Vidéo ajoutée : tes clips arriveront d'ici quelques minutes.");
  expect(router.refresh).toHaveBeenCalled();
  expect(onOpenChange).toHaveBeenCalledWith(false);
});

it("vidéo entière plus longue qu'un clip : temps d'analyse, temps restant, puis écran de choix", async () => {
  billing.fetchBalance.mockResolvedValue(balance(240, 20));
  videos.probeUrl.mockResolvedValue({ ...PROBE, duration_s: 7500 });
  videos.fetchQuote.mockResolvedValue({ minutes: 125, clip_credits: 1, left_minutes: 240 });
  videos.addVideo.mockResolvedValue({ id: 9, state: "preanalyzing", title: "Rediff", existing: false, credits_reserved: 0, mode: "choose" });
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://x.y/v" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await screen.findByText("Rediff");
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(videos.fetchQuote).toHaveBeenCalledWith(7500);
  await waitFor(() => expect((screen.getByRole("button", { name: "Trouver les moments" }) as HTMLButtonElement).disabled).toBe(false));
  expect(screen.getByText("Analyse de la rediff")).toBeTruthy();
  expect(screen.getByTestId("cost").textContent).toBe("2 h 05");
  expect(screen.getByTestId("balance-after").textContent).toBe("1 h 55");
  expect(screen.getByText(/1 clip par moment/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Trouver les moments" }));
  await waitFor(() => expect(videos.addVideo).toHaveBeenCalledWith({ url: PROBE.url, profile: "twitch", kind: "auto" }));
  expect(router.push).toHaveBeenCalledWith({ pathname: "/app/videos/[id]/moments", params: { id: 9 } });
});

it("temps d'analyse insuffisant : bouton désactivé, liens vers les packs et les formules", async () => {
  billing.fetchBalance.mockResolvedValue(balance(4, 20));
  videos.probeUrl.mockResolvedValue(PROBE);
  videos.fetchQuote.mockResolvedValue({ minutes: 11, clip_credits: 1, left_minutes: 4 });
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://x.y/v" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await screen.findByText("Rediff");
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(await screen.findByText("Temps d'analyse insuffisant : il te manque 7 min.")).toBeTruthy();
  expect((screen.getByRole("button", { name: "Trouver les moments" }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByRole("link", { name: "Voir les formules" }).getAttribute("href")).toContain("plans");
  expect(screen.getByRole("link", { name: "Acheter des heures de rediff" }).getAttribute("href")).toContain("packs");
});

it("plus d'heures de rediff : vidéo de 10 min au plus montée directement, coût en clips", async () => {
  billing.fetchBalance.mockResolvedValue(balance(0, 20));
  videos.probeUrl.mockResolvedValue(PROBE);
  videos.fetchQuote.mockResolvedValue({ minutes: 11, clip_credits: 1, left_minutes: 0, direct: true, direct_max_s: 600,
    direct_clips: 5 });
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://x.y/v" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await screen.findByText("Rediff");
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect((await screen.findByTestId("direct-hint")).textContent).toContain("Jusqu'à 5 clips");
  expect(screen.getByText("Clips réservés")).toBeTruthy();
  expect(screen.getByTestId("cost").textContent).toBe("5 clips");
  expect(screen.queryByText(/Temps d'analyse insuffisant/)).toBeNull();
  expect((screen.getByRole("button", { name: "Ajouter la vidéo" }) as HTMLButtonElement).disabled).toBe(false);
});

it("plus aucun clip : vidéo courte refusée, lien vers les packs de clips ; 402 de l'API traduit", async () => {
  billing.fetchBalance.mockResolvedValue(balance(240, 0));
  videos.probeUrl.mockResolvedValue({ ...PROBE, duration_s: 60 });
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://x.y/v" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await screen.findByText("Rediff");
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(screen.getByText("Solde insuffisant : il te manque 1 clip.")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Acheter des clips" })).toBeTruthy();
  expect((screen.getByRole("button", { name: "Ajouter la vidéo" }) as HTMLButtonElement).disabled).toBe(true);
  cleanup();
  // solde lu trop tôt : l'API tranche (402 en minutes)
  billing.fetchBalance.mockResolvedValue(balance(240, 20));
  videos.addVideo.mockRejectedValue(new AddVideoError("insufficient_credits", 125, 60, "minutes"));
  videos.fetchQuote.mockResolvedValue({ minutes: 1, clip_credits: 1, left_minutes: 240 });
  videos.probeUrl.mockResolvedValue(PROBE);
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://x.y/v" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await screen.findByText("Rediff");
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await waitFor(() => expect((screen.getByRole("button", { name: "Trouver les moments" }) as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(screen.getByRole("button", { name: "Trouver les moments" }));
  expect((await screen.findByRole("alert")).textContent).toBe("Temps d'analyse insuffisant : il te manque 1 h 05.");
});

it("compte sans limite : rien de débité, recherche possible", async () => {
  billing.fetchBalance.mockResolvedValue(balance(0, 0, true));
  videos.probeUrl.mockResolvedValue(PROBE);
  videos.fetchQuote.mockResolvedValue({ minutes: 11, clip_credits: 1, left_minutes: null });
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://x.y/v" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  await screen.findByText("Rediff");
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect(screen.getByText("Compte sans limite : rien ne sera débité.")).toBeTruthy();
  await waitFor(() => expect((screen.getByRole("button", { name: "Trouver les moments" }) as HTMLButtonElement).disabled).toBe(false));
});

it("plage invalide : message, pas d'étape suivante ; erreur d'aperçu traduite", async () => {
  billing.fetchBalance.mockResolvedValue(balance(240, 20));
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
  billing.fetchBalance.mockResolvedValue(balance(240, 20));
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

it("YouTube indisponible : message clair et bascule sur l'envoi du fichier", async () => {
  billing.fetchBalance.mockResolvedValue(balance(240, 20));
  videos.probeUrl.mockRejectedValue(new AddVideoError("youtube_unavailable"));
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://youtu.be/abc" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect((await screen.findByRole("alert")).textContent).toContain("YouTube est indisponible");
  expect(screen.getByRole("tab", { name: "Fichier" }).getAttribute("aria-selected")).toBe("true");
});

it("rediff réservée aux abonnés : message clair et bascule sur l'envoi du fichier", async () => {
  billing.fetchBalance.mockResolvedValue(balance(240, 20));
  videos.probeUrl.mockRejectedValue(new AddVideoError("sub_only"));
  view();
  fireEvent.change(screen.getByLabelText("Lien de la vidéo"), { target: { value: "https://www.twitch.tv/videos/2" } });
  fireEvent.click(screen.getByRole("button", { name: "Continuer" }));
  expect((await screen.findByRole("alert")).textContent).toContain("réservée aux abonnés");
  expect(screen.getByRole("tab", { name: "Fichier" }).getAttribute("aria-selected")).toBe("true");
  expect(screen.getByText(/Producteur vidéo/)).toBeTruthy();
});
