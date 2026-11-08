import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../../messages/fr.json";
import TikTokPublish from "./TikTokPublish";

vi.mock("@/i18n/navigation", () => ({ Link: ({ children }: { children: React.ReactNode }) => <a href="#">{children}</a>,
  getPathname: ({ locale, href }: { locale: string; href: { params: { token: string } } }) => `/${locale}/legende/${href.params.token}` }));

const CREATOR = {
  nickname: "Sly", username: "sly", display_name: "Sly", avatar: null, privacy_options: ["MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"],
  comment_disabled: false, duet_disabled: true, stitch_disabled: false, max_duration_s: 600,
};
const ACCOUNT = { enabled: true, account: { platform: "tiktok", display_name: "Sly", avatar: null, status: "ok" } };
let sent: unknown[] = [];

function api(account: unknown = ACCOUNT, posts: unknown[] = []) {
  sent = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const json = (d: unknown, status = 200) => new Response(JSON.stringify(d), { status });
    if (url.endsWith("/tiktok/account")) return json(account);
    if (url.endsWith("/tiktok/creator")) return json(CREATOR);
    if (url.endsWith("/clips/7/tiktok") && init?.method === "POST") {
      sent.push(JSON.parse(String(init.body)));
      return json({ id: 1, state: "scheduled" });
    }
    if (url.endsWith("/clips/7/tiktok")) return json({ posts });
    return json({}, 404);
  }));
}

beforeEach(() => api());
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const view = () => render(
  <NextIntlClientProvider locale="fr" messages={fr} timeZone="Europe/Paris">
    <TikTokPublish clipId={7} src="/backend/clips/7/video?x=1" ready durationS={20}
      meta={{ title: "Titre", description: "Il craque", hashtags: ["fyp"] }} fallbackCaption="Le moment" />
  </NextIntlClientProvider>);

async function openDialog() {
  view();
  fireEvent.click(await screen.findByRole("button", { name: "Publier sur TikTok" }));
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByText("Sly");
  return dialog;
}

it("fonction fermée à ce compte : rien d'affiché", async () => {
  api({ enabled: false, account: null });
  view();
  await waitFor(() => expect(fetch).toHaveBeenCalled());
  expect(screen.queryByRole("button", { name: "Publier sur TikTok" })).toBeNull();
});

it("publication directe : confidentialité sans valeur par défaut, exigée avant de publier", async () => {
  const dialog = await openDialog();
  expect((within(dialog).getByLabelText("Légende") as HTMLTextAreaElement).value).toBe("Il craque #fyp");
  const submit = within(dialog).getByRole("button", { name: "Publier" }) as HTMLButtonElement;
  expect(submit.disabled).toBe(true);
  expect(within(dialog).getAllByRole("radio", { checked: true }).map((r) => r.id)).toEqual(["tt-mode-direct", "tt-when-now"]);
  expect(within(dialog).queryByLabelText("Tout le monde")).toBeNull();          // pas permise par le compte
  expect((within(dialog).getByLabelText(/Duo/) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(within(dialog).getByLabelText("Moi uniquement"));
  expect(submit.disabled).toBe(false);
  expect(within(dialog).getByText(/confirmation d'utilisation de la musique/)).toBeTruthy();
  fireEvent.click(submit);
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toMatchObject({ mode: "direct", privacy: "SELF_ONLY", caption: "Il craque #fyp", allow_duet: false,
    scheduled_at: null });
});

it("contenu de marque : « Moi uniquement » désactivé, étiquette et accord affichés", async () => {
  const dialog = await openDialog();
  fireEvent.click(within(dialog).getByLabelText("Moi uniquement"));
  fireEvent.click(within(dialog).getByLabelText("Contenu commercial"));
  expect((within(dialog).getByRole("button", { name: "Publier" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(within(dialog).getByLabelText("Contenu de marque"));
  expect((within(dialog).getByLabelText(/Moi uniquement/) as HTMLButtonElement).disabled).toBe(true);
  expect(within(dialog).getByText("Ta vidéo sera étiquetée « Partenariat rémunéré ».")).toBeTruthy();
  expect(within(dialog).getByText(/politique sur le contenu de marque/)).toBeTruthy();
  fireEvent.click(within(dialog).getByLabelText("Amis"));
  expect((within(dialog).getByRole("button", { name: "Publier" }) as HTMLButtonElement).disabled).toBe(false);
});

it("brouillon : envoyé sans réglages de publication", async () => {
  const dialog = await openDialog();
  fireEvent.click(within(dialog).getByLabelText("Envoyer en brouillon"));
  expect(within(dialog).queryByText("Qui peut voir cette vidéo")).toBeNull();
  fireEvent.click(within(dialog).getByRole("button", { name: "Envoyer en brouillon" }));
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toMatchObject({ mode: "draft", privacy: null });
});

it("publications du clip affichées, annulation d'une publication programmée", async () => {
  api(ACCOUNT, [{ id: 3, clip_id: 7, mode: "direct", state: "scheduled", scheduled_at: "2026-10-14T16:00:00Z", scheduled: true,
    error: null, post_id: null, privacy: "SELF_ONLY", caption: "", created_at: null },
  { id: 2, clip_id: 7, mode: "direct", state: "failed", scheduled_at: "2026-10-12T16:00:00Z", scheduled: false,
    error: "refusé par TikTok (spam_risk)", post_id: null, privacy: "SELF_ONLY", caption: "", created_at: null }]);
  view();
  const list = await screen.findByRole("list", { name: "Publications TikTok" });
  expect(within(list).getByText(/Programmée le 14\/10\/2026/)).toBeTruthy();
  expect(within(list).getByText("Échec : refusé par TikTok (spam_risk)")).toBeTruthy();
  expect((screen.getByRole("button", { name: "Publier sur TikTok" }) as HTMLButtonElement).disabled).toBe(true);
  expect(within(list).getByRole("button", { name: "Annuler la publication" })).toBeTruthy();
});

it("publication immédiate pas encore envoyée : affichée en envoi, sans annulation", async () => {
  api(ACCOUNT, [{ id: 4, clip_id: 7, mode: "direct", state: "scheduled", scheduled_at: "2026-10-14T16:00:00Z", scheduled: false,
    error: null, post_id: null, privacy: "SELF_ONLY", caption: "", created_at: null }]);
  view();
  const list = await screen.findByRole("list", { name: "Publications TikTok" });
  expect(within(list).getByText("Envoi en cours")).toBeTruthy();
  expect(within(list).queryByRole("button", { name: "Annuler la publication" })).toBeNull();
});

it("avant l'audit : brouillon seulement, description générée, copiée, puis QR code vers la page à copier", async () => {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const json = (d: unknown, status = 200) => new Response(JSON.stringify(d), { status });
    if (url.endsWith("/tiktok/account")) return json({ ...ACCOUNT, direct: false });
    if (url.endsWith("/tiktok/creator")) return json(CREATOR);
    if (url.endsWith("/me/clips/7/description")) return json({ description: "Il craque 😳\n\n#fyp", hashtags: ["#fyp"] });
    if (url.endsWith("/clips/7/tiktok") && init?.method === "POST") {
      sent.push(JSON.parse(String(init.body)));
      return json({ id: 3, mode: "draft", state: "scheduled", caption_token: "3-abc" });
    }
    if (url.endsWith("/clips/7/tiktok")) return json({ posts: [] });
    return json({}, 404);
  });
  sent = [];
  vi.stubGlobal("fetch", fetchMock);
  const writeText = vi.fn(async () => undefined);
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  render(
    <NextIntlClientProvider locale="fr" messages={fr} timeZone="Europe/Paris">
      <TikTokPublish clipId={7} src="/backend/clips/7/video?x=1" ready durationS={20}
        meta={{ title: "Titre", description: "", hashtags: [] }} fallbackCaption="Le moment" />
    </NextIntlClientProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Publier sur TikTok" }));
  const dialog = await screen.findByRole("dialog");
  await waitFor(() => expect((within(dialog).getByLabelText("Légende") as HTMLTextAreaElement).value)
    .toBe("Il craque 😳\n\n#fyp"));
  expect(within(dialog).queryByLabelText("Publier directement")).toBeNull();
  expect(within(dialog).getByText(/publication directe arrive très bientôt/)).toBeTruthy();
  fireEvent.click(within(dialog).getByRole("button", { name: "Envoyer en brouillon" }));
  expect(await within(dialog).findByText("Envoyé dans ton TikTok")).toBeTruthy();
  expect(sent[0]).toMatchObject({ mode: "draft", caption: "Il craque 😳\n\n#fyp" });
  expect(writeText).toHaveBeenCalledWith("Il craque 😳\n\n#fyp");
  expect(within(dialog).getByText("La description est déjà copiée sur cet appareil.")).toBeTruthy();
  expect(await within(dialog).findByRole("img", { name: "Description à copier" })).toBeTruthy();
});
