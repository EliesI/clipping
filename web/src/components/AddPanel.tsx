"use client";
// Panneau « Ajouter » : bande de texte, B-roll et musique à la tête de lecture, fichiers déjà importés.
import { useState } from "react";
import type { ChangeEvent, Dispatch } from "react";
import { uploadAsset } from "@/lib/api";
import type { HistoryAction } from "@/lib/montage";
import { assetKind, newBand, newBroll, newMusic } from "@/lib/panels";
import type { Montage } from "@/lib/types";
import type { Selection } from "./Timeline";

interface Props { clipId: number; montage: Montage; time: number; assets: string[]; onAsset: (name: string) => void;
  dispatch: Dispatch<HistoryAction>; onSelect: (s: Selection) => void; }

export default function AddPanel({ clipId, montage: m, time, assets, onAsset, dispatch, onSelect }: Props) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const addBroll = (asset: string, duration: number | null) => {
    dispatch({ type: "addItem", key: "broll", item: newBroll(asset, duration, time, m.trim) });
    onSelect({ track: "broll", id: String(m.broll.length) });
  };
  const addMusic = (asset: string, duration: number | null) => {
    dispatch({ type: "addItem", key: "music", item: newMusic(asset, duration, time, m.trim) });
    onSelect({ track: "music", id: String(m.music.length) });
  };

  const upload = (kind: "broll" | "music") => async (ev: ChangeEvent<HTMLInputElement>) => {
    const file = ev.target.files?.[0];
    ev.target.value = "";   // le même fichier pourra être choisi de nouveau
    if (!file) return;
    setBusy(`Import de ${file.name}…`); setError(null);
    try {
      const r = await uploadAsset(clipId, file);
      onAsset(r.name);
      if (kind === "music" && r.kind !== "audio") throw new Error(`${r.name} n'est pas un fichier son : ajoute-le comme B-roll`);
      if (kind === "broll" && r.kind === "audio") throw new Error(`${r.name} est un fichier son : ajoute-le comme musique`);
      if (kind === "broll") addBroll(r.name, r.kind === "video" ? r.duration : null); else addMusic(r.name, r.duration);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <h3>Ajouter au montage</h3>
      <p className="muted">Les éléments sont placés à la tête de lecture ; déplace-les ensuite dans la timeline.</p>
      <button type="button" className="wide" onClick={() => {
        dispatch({ type: "addItem", key: "bands", item: newBand(time, m.trim) });
        onSelect({ track: "bands", id: String(m.bands.length) });
      }}>+ Bande</button>
      <label className="wide file">+ B-roll (image ou vidéo)
        <input type="file" accept="image/png,image/jpeg,image/webp,video/*,.mkv" disabled={!!busy} onChange={upload("broll")} />
      </label>
      <label className="wide file">+ Musique
        <input type="file" accept="audio/*" disabled={!!busy} onChange={upload("music")} />
      </label>
      {busy && <p className="muted" role="status">{busy}</p>}
      {error && <p className="danger" role="alert">{error}</p>}

      <h3>Fichiers importés</h3>
      {assets.length === 0 && <p className="muted">Aucun fichier importé pour ce clip.</p>}
      <ul className="asset-list">
        {assets.map((a) => (
          <li key={a}>
            <span title={a}>{a}</span>
            {assetKind(a) === "audio"
              ? <button type="button" onClick={() => addMusic(a, null)}>+ Musique</button>
              : <button type="button" onClick={() => addBroll(a, null)}>+ B-roll</button>}
          </li>
        ))}
      </ul>
    </>
  );
}
