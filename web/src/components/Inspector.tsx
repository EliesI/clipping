"use client";
// Panneau « Sélection » : réglages de l'élément choisi dans la timeline.
import type { Dispatch } from "react";
import { frameAt } from "@/lib/framing";
import type { HistoryAction } from "@/lib/montage";
import { assetKind, canStack, fmtTime, freeSpan, insertedIndex } from "@/lib/panels";
import type { EditorData, Layout, Montage } from "@/lib/types";
import { Check, Color, Field, FontSelect, Num, Range, Text, type Edit } from "./fields";
import type { Selection } from "./Timeline";

interface Props { data: EditorData; montage: Montage; selected: Selection; assets: string[];
  dispatch: Dispatch<HistoryAction>; edit: Edit; onSelect: (s: Selection) => void; }

const LAYOUTS: [Layout | "", string][] = [["", "automatique"], ["S0", "1 personne (gauche)"], ["S1", "1 personne (droite)"],
  ["DUO", "2 personnes"], ["FIT", "image entière"], ["STACK", "écran partagé"]];

const pct = (v: number) => `${Math.round(v * 100)} %`;

export default function Inspector(props: Props) {
  const { selected } = props;
  if (!selected) return <p className="muted">Clique un élément de la timeline pour le régler.</p>;
  switch (selected.track) {
    case "clip": return <ClipPanel {...props} />;
    case "framing": return selected.id.startsWith("seg-") ? <SegmentPanel {...props} index={Number(selected.id.slice(4))} />
      : <ShotPanel {...props} index={Number(selected.id.slice(5))} />;
    case "words": return <WordPanel {...props} index={Number(selected.id)} />;
    case "bands": return <BandPanel {...props} index={Number(selected.id)} />;
    case "broll": return <BrollPanel {...props} index={Number(selected.id)} />;
    case "music": return <MusicPanel {...props} index={Number(selected.id)} />;
  }
}

const Gone = () => <p className="muted">Cet élément n&apos;existe plus.</p>;

function ClipPanel({ montage: m, edit }: Props) {
  const { start, end } = m.trim;
  return (
    <>
      <h3>Bornes du clip</h3>
      <Num label="Début (s)" value={start} step={0.01} onChange={(v) => edit("trim.start", { type: "setTrim", start: v, end })} />
      <Num label="Fin (s)" value={end} step={0.01} onChange={(v) => edit("trim.end", { type: "setTrim", start, end: v })} />
      <p className="muted">Durée : {fmtTime(end - start)} (de 5 à 180 s, au plus 30 s au-delà des bornes d&apos;origine).</p>
    </>
  );
}

function ShotPanel({ data, montage: m, index, dispatch, onSelect }: Props & { index: number }) {
  const plan = data.plan, sh = plan?.shots[index];
  if (!plan || !sh) return <Gone />;
  const lo = plan.start + sh.a / plan.fps, hi = plan.start + sh.b / plan.fps;
  const free = freeSpan(lo, hi, m.framing);
  const retouch = () => {
    if (!free) return;
    const seg = { start: +free.start.toFixed(3), end: +free.end.toFixed(3) };
    dispatch({ type: "upsertSegment", index: null, seg });
    onSelect({ track: "framing", id: `seg-${insertedIndex(m.framing, seg)}` });
  };
  return (
    <>
      <h3>Plan automatique</h3>
      <p className="muted">De {fmtTime(lo)} à {fmtTime(hi)}, cadré par l&apos;analyse.</p>
      <button type="button" className="wide" disabled={!free} onClick={retouch}>Retoucher ce plan</button>
      {!free && <p className="muted">Ce plan est déjà entièrement retouché.</p>}
    </>
  );
}

function SegmentPanel({ data, montage: m, index, dispatch, edit, onSelect }: Props & { index: number }) {
  const seg = m.framing[index];
  if (!seg) return <Gone />;
  const auto = data.plan ? frameAt(data.plan, seg.start, null) : null;
  const h = data.plan?.src_h ?? data.video.height;
  const stackOk = canStack(seg.start, seg.end, data.stack_spans);
  const set = (key: string, patch: Partial<typeof seg>) =>
    edit(`seg${index}.${key}`, { type: "upsertSegment", index, seg: { ...seg, ...patch } });
  return (
    <>
      <h3>Cadrage retouché</h3>
      <Num label="Début (s)" value={seg.start} step={0.01} onChange={(v) => set("start", { start: v })} />
      <Num label="Fin (s)" value={seg.end} step={0.01} onChange={(v) => set("end", { end: v })} />
      <Field label="Type" id={`seg-layout-${index}`}>
        <select id={`seg-layout-${index}`} value={seg.layout ?? ""}
                onChange={(e) => set("layout", { layout: (e.target.value || null) as Layout | null })}>
          {LAYOUTS.map(([v, l]) => (
            <option key={v} value={v} disabled={v === "STACK" && !stackOk && seg.layout !== "STACK"}>
              {v === "STACK" && !stackOk ? `${l} (une seule personne ici)` : l}
            </option>
          ))}
        </select>
      </Field>
      <Range label="Position" min={0} max={1} step={0.001} value={seg.x ?? auto?.x ?? 0.5} format={pct}
             onChange={(v) => set("x", { x: v })}
             reset={{ onClick: () => dispatch({ type: "upsertSegment", index, seg: { ...seg, x: null } }), disabled: seg.x == null }} />
      <Range label="Zoom" min={Math.round(h * 0.35)} max={h} step={2} value={seg.zoom ?? auto?.zoom ?? h}
             format={(v) => pct(v / h)} onChange={(v) => set("zoom", { zoom: Math.round(v) })}
             reset={{ onClick: () => dispatch({ type: "upsertSegment", index, seg: { ...seg, zoom: null } }), disabled: seg.zoom == null }} />
      <p className="muted">Zoom : part de la hauteur de la source gardée à l&apos;image.</p>
      <button type="button" className="wide danger" onClick={() => { dispatch({ type: "removeSegment", index }); onSelect(null); }}>
        Supprimer la retouche
      </button>
    </>
  );
}

function WordPanel({ data, montage: m, index, dispatch, edit }: Props & { index: number }) {
  const w = data.words[index - data.word_offset];
  if (!w) return <Gone />;
  const e = m.words[String(index)] ?? {};
  const text = e.text ?? w.w.trim();
  const keyword = m.hook_keyword ?? data.clip.hook_keyword;
  const isKeyword = !!keyword && keyword.toLowerCase() === text.trim().toLowerCase();
  const set = (key: string, patch: typeof e) => edit(`word${index}.${key}`, { type: "setWord", index, edit: { ...e, ...patch } });
  return (
    <>
      <h3>Mot</h3>
      <Text label="Texte" value={text} maxLength={60} onChange={(v) => set("text", { text: v })} />
      <Num label="Début (s)" value={e.start ?? w.s} step={0.01} onChange={(v) => set("start", { start: v })} />
      <Num label="Fin (s)" value={e.end ?? w.e} step={0.01} onChange={(v) => set("end", { end: v })} />
      <Check label="Masquer" value={!!e.hidden} onChange={(v) => dispatch({ type: "setWord", index, edit: { ...e, hidden: v } })} />
      <Check label="Mot-clé de l'accroche" value={isKeyword}
             onChange={(v) => dispatch({ type: "setKeyword", word: v ? text.trim() : null })} />
      <p className="muted">Mot-clé actuel : {keyword ?? "aucun"}{m.hook_keyword ? "" : " (choisi automatiquement)"}.</p>
      <button type="button" className="wide" disabled={Object.keys(e).length === 0}
              onClick={() => dispatch({ type: "setWord", index, edit: null })}>Revenir au mot d&apos;origine</button>
    </>
  );
}

function Remove({ onClick }: { onClick: () => void }) {
  return <button type="button" className="wide danger" onClick={onClick}>Supprimer</button>;
}

function Span({ start, end, set }: { start: number; end: number; set: (key: string, patch: { start?: number; end?: number }) => void }) {
  return (
    <>
      <Num label="Début (s)" value={start} step={0.01} onChange={(v) => set("start", { start: v })} />
      <Num label="Fin (s)" value={end} step={0.01} onChange={(v) => set("end", { end: v })} />
    </>
  );
}

function BandPanel({ data, montage: m, index, dispatch, edit, onSelect }: Props & { index: number }) {
  const b = m.bands[index];
  if (!b) return <Gone />;
  const set = (key: string, patch: Partial<typeof b>) => edit(`band${index}.${key}`, { type: "updateItem", key: "bands", index, patch });
  return (
    <>
      <h3>Bande de texte</h3>
      <Text label="Texte" value={b.text} maxLength={200} multiline onChange={(v) => set("text", { text: v })} />
      <Span start={b.start} end={b.end} set={set} />
      <FontSelect label="Police" fonts={data.fonts} font={b.font} bold={b.bold}
                  onChange={(f) => set("font", { font: f.ass, bold: f.bold })} />
      <Num label="Taille" value={b.size} min={12} max={300} onChange={(v) => set("size", { size: Math.round(v) })} />
      <Color label="Couleur" value={b.color} onChange={(v) => set("color", { color: v })} />
      <Color label="Fond" value={b.background} onChange={(v) => set("background", { background: v })} />
      <Range label="Marge du fond" min={0} max={80} value={b.padding} onChange={(v) => set("padding", { padding: v })} />
      <Range label="Hauteur (px)" min={0} max={1920} step={2} value={b.y} onChange={(v) => set("y", { y: v })} />
      <Check label="Toute la largeur" value={b.full_width} onChange={(v) => set("full_width", { full_width: v })} />
      <Remove onClick={() => { dispatch({ type: "removeItem", key: "bands", index }); onSelect(null); }} />
    </>
  );
}

function AssetSelect({ value, assets, kind, onChange }: { value: string; assets: string[]; kind: "audio" | "visual";
  onChange: (v: string) => void }) {
  const list = assets.filter((a) => assetKind(a) === kind);
  if (!list.includes(value)) list.unshift(value);
  return (
    <Field label="Fichier" id="asset-select">
      <select id="asset-select" value={value} onChange={(e) => onChange(e.target.value)}>
        {list.map((a) => <option key={a} value={a}>{a}</option>)}
      </select>
    </Field>
  );
}

function BrollPanel({ montage: m, index, assets, dispatch, edit, onSelect }: Props & { index: number }) {
  const b = m.broll[index];
  if (!b) return <Gone />;
  const set = (key: string, patch: Partial<typeof b>) => edit(`broll${index}.${key}`, { type: "updateItem", key: "broll", index, patch });
  return (
    <>
      <h3>B-roll</h3>
      <AssetSelect value={b.asset} assets={assets} kind="visual" onChange={(v) => set("asset", { asset: v })} />
      <Span start={b.start} end={b.end} set={set} />
      <Field label="Affichage" id={`broll-fit-${index}`}>
        <select id={`broll-fit-${index}`} value={b.fit} onChange={(e) => set("fit", { fit: e.target.value as "cover" | "contain" })}>
          <option value="cover">plein écran (recadré)</option>
          <option value="contain">image entière (fond flou)</option>
        </select>
      </Field>
      <Check label="Son du B-roll" value={b.sound} onChange={(v) => set("sound", { sound: v })} />
      <Num label="Départ dans le fichier (s)" value={b.offset} min={0} step={0.1} onChange={(v) => set("offset", { offset: Math.max(0, v) })} />
      <Remove onClick={() => { dispatch({ type: "removeItem", key: "broll", index }); onSelect(null); }} />
    </>
  );
}

function MusicPanel({ montage: m, index, assets, dispatch, edit, onSelect }: Props & { index: number }) {
  const mu = m.music[index];
  if (!mu) return <Gone />;
  const set = (key: string, patch: Partial<typeof mu>) => edit(`music${index}.${key}`, { type: "updateItem", key: "music", index, patch });
  return (
    <>
      <h3>Musique</h3>
      <AssetSelect value={mu.asset} assets={assets} kind="audio" onChange={(v) => set("asset", { asset: v })} />
      <Span start={mu.start} end={mu.end} set={set} />
      <Num label="Départ dans le fichier (s)" value={mu.offset} min={0} step={0.1} onChange={(v) => set("offset", { offset: Math.max(0, v) })} />
      <Range label="Volume" min={0} max={1} step={0.01} value={mu.volume} format={pct} onChange={(v) => set("volume", { volume: v })} />
      <Range label="Volume de la voix" min={0} max={1.5} step={0.01} value={m.voice_volume} format={pct}
             onChange={(v) => edit("voice", { type: "setVoiceVolume", value: v })} />
      <Remove onClick={() => { dispatch({ type: "removeItem", key: "music", index }); onSelect(null); }} />
    </>
  );
}
