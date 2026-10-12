import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import fr from "../../../messages/fr.json";

const upload = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<typeof import("@/lib/api")>()), uploadAsset: upload }));
const toastError = vi.hoisted(() => vi.fn());
vi.mock("sonner", () => ({ toast: { error: toastError } }));

import LogoMenu from "./LogoMenu";

afterEach(() => { cleanup(); vi.clearAllMocks(); });

function setup(assets: string[]) {
  const onPick = vi.fn(), onAsset = vi.fn();
  render(<NextIntlClientProvider locale="fr" messages={fr} timeZone="Europe/Paris">
    <LogoMenu clipId={7} assets={assets} onAsset={onAsset} onPick={onPick}
              trigger={<button type="button">+ Logo</button>} />
  </NextIntlClientProvider>);
  // menu Radix : ouvert au clavier (jsdom n'a pas de vrais pointeurs)
  fireEvent.keyDown(screen.getByRole("button", { name: "+ Logo" }), { key: "Enter" });
  return { onPick, onAsset };
}

it("+ Logo : seules les images déjà importées sont proposées ; en choisir une", async () => {
  const p = setup(["intro.mp4", "logo.png", "musique.mp3", "photo.JPG"]);
  const items = await screen.findAllByRole("menuitem");
  expect(items.map((i) => i.textContent)).toEqual(["logo.png", "photo.JPG", "Importer une image…"]);
  fireEvent.click(items[0]);
  expect(p.onPick).toHaveBeenCalledWith("logo.png");
});

it("+ Logo : importer une image (formats image seulement), puis la poser", async () => {
  const p = setup([]);
  expect(await screen.findByText("Aucune image importée pour ce clip.")).toBeTruthy();
  const input = screen.getByLabelText("Importer une image…", { selector: "input" }) as HTMLInputElement;
  expect(input.accept).toBe("image/png,image/jpeg,image/webp");
  upload.mockResolvedValueOnce({ name: "logo.png", kind: "image", duration: null });
  fireEvent.change(input, { target: { files: [new File(["x"], "logo.png", { type: "image/png" })] } });
  await waitFor(() => expect(p.onPick).toHaveBeenCalledWith("logo.png"));
  expect(p.onAsset).toHaveBeenCalledWith("logo.png");
  expect(upload).toHaveBeenCalledWith(7, expect.any(File));
  // fichier qui n'est pas une image : importé (liste des fichiers) mais pas posé
  upload.mockResolvedValueOnce({ name: "clip.mp4", kind: "video", duration: 3 });
  fireEvent.change(input, { target: { files: [new File(["x"], "clip.mp4", { type: "video/mp4" })] } });
  await waitFor(() => expect(toastError).toHaveBeenCalled());
  expect(p.onPick).toHaveBeenCalledTimes(1);
});
