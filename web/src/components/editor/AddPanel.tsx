"use client";
// Panneau « Ajouter » : bande de texte, B-roll et musique à la tête de lecture, fichiers déjà importés.
import { useState } from "react";
import type { ChangeEvent, Dispatch } from "react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { uploadAsset } from "@/lib/api";
import type { HistoryAction } from "@/lib/montage";
import { msg, type Msg } from "@/lib/msg";
import { apiErrorMsg, assetKind, newBand, newBroll, newMusic } from "@/lib/panels";
import type { Montage } from "@/lib/types";
import { DRAG_MIME, type Selection } from "./Timeline";
import { useMsg } from "./useMsg";

/** Bouton de choix de fichier : le champ reste atteignable au clavier (masqué visuellement, pas retiré). */
const FILE_BUTTON = "w-full cursor-pointer focus-within:ring-2 focus-within:ring-focus focus-within:ring-offset-2 has-[:disabled]:opacity-50";

interface Props { clipId: number; montage: Montage; time: number; assets: string[]; onAsset: (name: string) => void;
  dispatch: Dispatch<HistoryAction>; onSelect: (s: Selection) => void; }

export default function AddPanel({ clipId, montage: m, time, assets, onAsset, dispatch, onSelect }: Props) {
  const t = useTranslations("editor.add");
  const tm = useMsg();
  const [busy, setBusy] = useState<string | null>(null);   // nom du fichier en cours d'import
  const [error, setError] = useState<Msg | null>(null);

  const addBroll = (asset: string, duration: number | null) => {
    dispatch({ type: "addItem", key: "broll", item: newBroll(asset, duration, time, m.trim) });
    onSelect({ track: "broll", id: String(m.broll.length), ids: [String(m.broll.length)] });
  };
  const addMusic = (asset: string, duration: number | null) => {
    dispatch({ type: "addItem", key: "music", item: newMusic(asset, duration, time, m.trim) });
    onSelect({ track: "music", id: String(m.music.length), ids: [String(m.music.length)] });
  };

  const upload = (kind: "broll" | "music") => async (ev: ChangeEvent<HTMLInputElement>) => {
    const file = ev.target.files?.[0];
    ev.target.value = "";   // le même fichier pourra être choisi de nouveau
    if (!file) return;
    setBusy(file.name); setError(null);
    try {
      const r = await uploadAsset(clipId, file);
      onAsset(r.name);
      if (kind === "music" && r.kind !== "audio") setError(msg("editor.add.notAudio", { name: r.name }));
      else if (kind === "broll" && r.kind === "audio") setError(msg("editor.add.isAudio", { name: r.name }));
      else if (kind === "broll") addBroll(r.name, r.kind === "video" ? r.duration : null);
      else addMusic(r.name, r.duration);
    } catch (e) {
      setError(apiErrorMsg(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <h3>{t("heading")}</h3>
      <p className="muted">{t("help")}</p>
      <div className="mb-2 flex flex-col gap-2">
        <Button type="button" variant="secondary" size="sm" className="w-full" draggable title={t("dragHint")}
                onDragStart={(e) => { e.dataTransfer.setData(DRAG_MIME, JSON.stringify({ kind: "band" })); e.dataTransfer.effectAllowed = "copy"; }}
                onClick={() => {
          dispatch({ type: "addItem", key: "bands", item: newBand(time, m.trim, t("bandDefault")) });
          onSelect({ track: "bands", id: String(m.bands.length), ids: [String(m.bands.length)] });
        }}>{t("band")}</Button>
        <Button asChild variant="secondary" size="sm" className={FILE_BUTTON}>
          <label>{t("broll")}
            <input type="file" className="sr-only" accept="image/png,image/jpeg,image/webp,video/*,.mkv" disabled={!!busy}
                   onChange={upload("broll")} />
          </label>
        </Button>
        <Button asChild variant="secondary" size="sm" className={FILE_BUTTON}>
          <label>{t("music")}
            <input type="file" className="sr-only" accept="audio/*" disabled={!!busy} onChange={upload("music")} />
          </label>
        </Button>
      </div>
      {busy && <p className="muted" role="status">{t("importing", { name: busy })}</p>}
      {error && <p className="danger" role="alert">{tm(error)}</p>}

      <h3>{t("imported")}</h3>
      {assets.length === 0 && <p className="muted">{t("none")}</p>}
      <ul className="asset-list">
        {assets.map((a) => (
          <li key={a} draggable title={t("dragHint")} className="asset-drag"
              onDragStart={(e) => { e.dataTransfer.setData(DRAG_MIME, JSON.stringify({ kind: "asset", asset: a })); e.dataTransfer.effectAllowed = "copy"; }}>
            <span title={a}>{a}</span>
            {assetKind(a) === "audio"
              ? <Button type="button" variant="ghost" size="sm" onClick={() => addMusic(a, null)}>{t("addMusic")}</Button>
              : <Button type="button" variant="ghost" size="sm" onClick={() => addBroll(a, null)}>{t("addBroll")}</Button>}
          </li>
        ))}
      </ul>
    </>
  );
}
