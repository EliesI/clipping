"use client";
// Panneau « Sélection » : réglages de l'élément choisi dans la timeline.
import type { Dispatch } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { keptDuration } from "@/lib/cuts";
import { frameAt } from "@/lib/framing";
import type { HistoryAction } from "@/lib/montage";
import { assetKind, canStack, fmtTime, freeSpan, insertedIndex } from "@/lib/panels";
import type { EditorData, Layout, Montage } from "@/lib/types";
import { overlayFade } from "@/lib/zones";
import { Check, Choice, Color, Field, FontSelect, Num, Range, Text, type Edit } from "./fields";
import type { Selection } from "./Timeline";

interface Props { data: EditorData; montage: Montage; selected: Selection; assets: string[];
  dispatch: Dispatch<HistoryAction>; edit: Edit; onSelect: (s: Selection) => void; }

const LAYOUTS: (Layout | "")[] = ["", "S0", "STACK", "FIT", "GAME"];

/** Traductions de l'inspecteur et format des temps dans la langue de la page. */
function useInspector() {
  const t = useTranslations("editor.inspector");
  const locale = useLocale();
  return { t, time: (s: number) => fmtTime(s, locale) };
}

const pct = (v: number) => `${Math.round(v * 100)} %`;

export default function Inspector(props: Props) {
  const { selected } = props;
  const { t } = useInspector();
  if (!selected) return <p className="muted">{t("empty")}</p>;
  switch (selected.track) {
    case "clip": return <ClipPanel {...props} />;
    case "framing": return selected.id.startsWith("seg-") ? <SegmentPanel {...props} index={Number(selected.id.slice(4))} />
      : <ShotPanel {...props} index={Number(selected.id.slice(5))} />;
    case "words": return <WordPanel {...props} index={Number(selected.id)} />;
    case "bands": return <BandPanel {...props} index={Number(selected.id)} />;
    case "broll": return <BrollPanel {...props} index={Number(selected.id)} />;
    case "music": return <MusicPanel {...props} index={Number(selected.id)} />;
    case "overlays": return <OverlayPanel {...props} index={Number(selected.id)} />;
  }
}

function Gone() {
  const { t } = useInspector();
  return <p className="muted">{t("gone")}</p>;
}

function ClipPanel({ montage: m, edit }: Props) {
  const { t, time } = useInspector();
  const { start, end } = m.trim;
  return (
    <>
      <h3>{t("clipBounds")}</h3>
      <Num label={t("start")} value={start} step={0.01} onChange={(v) => edit("trim.start", { type: "setTrim", start: v, end })} />
      <Num label={t("end")} value={end} step={0.01} onChange={(v) => edit("trim.end", { type: "setTrim", start, end: v })} />
      <p className="muted">{t("duration", { duration: time(keptDuration(m)) })}</p>
    </>
  );
}

function ShotPanel({ data, montage: m, index, dispatch, onSelect }: Props & { index: number }) {
  const { t, time } = useInspector();
  const plan = data.plan, sh = plan?.shots[index];
  if (!plan || !sh) return <Gone />;
  const lo = plan.start + sh.a / plan.fps, hi = plan.start + sh.b / plan.fps;
  const free = freeSpan(lo, hi, m.framing);
  const retouch = () => {
    if (!free) return;
    const seg = { start: +free.start.toFixed(3), end: +free.end.toFixed(3) };
    dispatch({ type: "upsertSegment", index: null, seg });
    const id = `seg-${insertedIndex(m.framing, seg)}`;
    onSelect({ track: "framing", id, ids: [id] });
  };
  return (
    <>
      <h3>{t("autoShot")}</h3>
      <p className="muted">{t("autoShotRange", { from: time(lo), to: time(hi) })}</p>
      <Button type="button" variant="secondary" size="sm" className="mb-2 w-full" disabled={!free} onClick={retouch}>{t("retouch")}</Button>
      {!free && <p className="muted">{t("fullyRetouched")}</p>}
    </>
  );
}

function SegmentPanel({ data, montage: m, index, dispatch, edit, onSelect }: Props & { index: number }) {
  const { t } = useInspector();
  const seg = m.framing[index];
  if (!seg) return <Gone />;
  const auto = data.plan ? frameAt(data.plan, seg.start, null) : null;
  const h = data.plan?.src_h ?? data.video.height;
  const stackOk = canStack(seg.start, seg.end, data.stack_spans);
  const set = (key: string, patch: Partial<typeof seg>) =>
    edit(`seg${index}.${key}`, { type: "upsertSegment", index, seg: { ...seg, ...patch } });
  return (
    <>
      <h3>{t("segment")}</h3>
      <Num label={t("start")} value={seg.start} step={0.01} onChange={(v) => set("start", { start: v })} />
      <Num label={t("end")} value={seg.end} step={0.01} onChange={(v) => set("end", { end: v })} />
      <Field label={t("type")} id={`seg-layout-${index}`}>
        <Choice id={`seg-layout-${index}`} value={seg.layout ?? ""}
                onChange={(v) => set("layout", { layout: (v || null) as Layout | null })}
                options={(seg.layout && !LAYOUTS.includes(seg.layout) ? [...LAYOUTS, seg.layout] : LAYOUTS).map((v) => {
                  const l = t(`layoutOptions.${v || "auto"}`);
                  return { value: v, disabled: v === "STACK" && !stackOk && seg.layout !== "STACK",
                    label: v === "STACK" && !stackOk ? t("stackUnavailable", { label: l }) : l };
                })} />
      </Field>
      <Range label={t("position")} min={0} max={1} step={0.001} value={seg.x ?? auto?.x ?? 0.5} format={pct}
             onChange={(v) => set("x", { x: v })}
             reset={{ onClick: () => dispatch({ type: "upsertSegment", index, seg: { ...seg, x: null } }), disabled: seg.x == null }} />
      <Range label={t("zoom")} min={Math.round(h * 0.35)} max={h} step={2} value={seg.zoom ?? auto?.zoom ?? h}
             format={(v) => pct(v / h)} onChange={(v) => set("zoom", { zoom: Math.round(v) })}
             reset={{ onClick: () => dispatch({ type: "upsertSegment", index, seg: { ...seg, zoom: null } }), disabled: seg.zoom == null }} />
      <p className="muted">{t("zoomHelp")}</p>
      <Button type="button" variant="outline" size="sm" className="w-full text-danger-ink"
              onClick={() => { dispatch({ type: "removeSegment", index }); onSelect(null); }}>
        {t("removeRetouch")}
      </Button>
    </>
  );
}

function WordPanel({ data, montage: m, index, dispatch, edit }: Props & { index: number }) {
  const { t } = useInspector();
  const w = data.words[index - data.word_offset];
  if (!w) return <Gone />;
  const e = m.words[String(index)] ?? {};
  const text = e.text ?? w.w.trim();
  const keyword = m.hook_keyword ?? data.clip.hook_keyword;
  const isKeyword = !!keyword && keyword.toLowerCase() === text.trim().toLowerCase();
  const set = (key: string, patch: typeof e) => edit(`word${index}.${key}`, { type: "setWord", index, edit: { ...e, ...patch } });
  return (
    <>
      <h3>{t("word")}</h3>
      <Text label={t("text")} value={text} maxLength={60} onChange={(v) => set("text", { text: v })} />
      <Num label={t("start")} value={e.start ?? w.s} step={0.01} onChange={(v) => set("start", { start: v })} />
      <Num label={t("end")} value={e.end ?? w.e} step={0.01} onChange={(v) => set("end", { end: v })} />
      <Check label={t("hide")} value={!!e.hidden} onChange={(v) => dispatch({ type: "setWord", index, edit: { ...e, hidden: v } })} />
      <Check label={t("keyword")} value={isKeyword}
             onChange={(v) => dispatch({ type: "setKeyword", word: v ? text.trim() : null })} />
      <p className="muted">{t(m.hook_keyword ? "keywordCurrent" : "keywordAuto", { keyword: keyword ?? t("keywordNone") })}</p>
      <Button type="button" variant="secondary" size="sm" className="w-full" disabled={Object.keys(e).length === 0}
              onClick={() => dispatch({ type: "setWord", index, edit: null })}>{t("revertWord")}</Button>
    </>
  );
}

function Remove({ onClick }: { onClick: () => void }) {
  const { t } = useInspector();
  return <Button type="button" variant="outline" size="sm" className="w-full text-danger-ink" onClick={onClick}>{t("remove")}</Button>;
}

function Span({ start, end, set }: { start: number; end: number; set: (key: string, patch: { start?: number; end?: number }) => void }) {
  const { t } = useInspector();
  return (
    <>
      <Num label={t("start")} value={start} step={0.01} onChange={(v) => set("start", { start: v })} />
      <Num label={t("end")} value={end} step={0.01} onChange={(v) => set("end", { end: v })} />
    </>
  );
}

function BandPanel({ data, montage: m, index, dispatch, edit, onSelect }: Props & { index: number }) {
  const { t } = useInspector();
  const b = m.bands[index];
  if (!b) return <Gone />;
  const set = (key: string, patch: Partial<typeof b>) => edit(`band${index}.${key}`, { type: "updateItem", key: "bands", index, patch });
  return (
    <>
      <h3>{t("band")}</h3>
      <Text label={t("text")} value={b.text} maxLength={200} multiline onChange={(v) => set("text", { text: v })} />
      <Span start={b.start} end={b.end} set={set} />
      <FontSelect label={t("font")} fonts={data.fonts} font={b.font} bold={b.bold}
                  onChange={(f) => set("font", { font: f.ass, bold: f.bold })} />
      <Num label={t("size")} value={b.size} min={12} max={300} onChange={(v) => set("size", { size: Math.round(v) })} />
      <Color label={t("color")} value={b.color} onChange={(v) => set("color", { color: v })} />
      <Color label={t("background")} value={b.background} onChange={(v) => set("background", { background: v })} />
      <Range label={t("padding")} min={0} max={80} value={b.padding} onChange={(v) => set("padding", { padding: v })} />
      <Range label={t("height")} min={0} max={1920} step={2} value={b.y} onChange={(v) => set("y", { y: v })} />
      <Check label={t("fullWidth")} value={b.full_width} onChange={(v) => set("full_width", { full_width: v })} />
      <Remove onClick={() => { dispatch({ type: "removeItem", key: "bands", index }); onSelect(null); }} />
    </>
  );
}

function AssetSelect({ value, assets, kind, onChange }: { value: string; assets: string[]; kind: "audio" | "visual";
  onChange: (v: string) => void }) {
  const { t } = useInspector();
  const list = assets.filter((a) => assetKind(a) === kind);
  if (!list.includes(value)) list.unshift(value);
  return (
    <Field label={t("file")} id="asset-select">
      <Choice id="asset-select" value={value} onChange={onChange} options={list.map((a) => ({ value: a, label: a }))} />
    </Field>
  );
}

function BrollPanel({ montage: m, index, assets, dispatch, edit, onSelect }: Props & { index: number }) {
  const { t } = useInspector();
  const b = m.broll[index];
  if (!b) return <Gone />;
  const set = (key: string, patch: Partial<typeof b>) => edit(`broll${index}.${key}`, { type: "updateItem", key: "broll", index, patch });
  return (
    <>
      <h3>{t("broll")}</h3>
      <AssetSelect value={b.asset} assets={assets} kind="visual" onChange={(v) => set("asset", { asset: v })} />
      <Span start={b.start} end={b.end} set={set} />
      <Field label={t("display")} id={`broll-fit-${index}`}>
        <Choice id={`broll-fit-${index}`} value={b.fit} onChange={(v) => set("fit", { fit: v as "cover" | "contain" })}
                options={[{ value: "cover", label: t("fitCover") }, { value: "contain", label: t("fitContain") }]} />
      </Field>
      <Check label={t("brollSound")} value={b.sound} onChange={(v) => set("sound", { sound: v })} />
      <Num label={t("fileOffset")} value={b.offset} min={0} step={0.1} onChange={(v) => set("offset", { offset: Math.max(0, v) })} />
      <Remove onClick={() => { dispatch({ type: "removeItem", key: "broll", index }); onSelect(null); }} />
    </>
  );
}

function MusicPanel({ montage: m, index, assets, dispatch, edit, onSelect }: Props & { index: number }) {
  const { t } = useInspector();
  const mu = m.music[index];
  if (!mu) return <Gone />;
  const set = (key: string, patch: Partial<typeof mu>) => edit(`music${index}.${key}`, { type: "updateItem", key: "music", index, patch });
  return (
    <>
      <h3>{t("music")}</h3>
      <AssetSelect value={mu.asset} assets={assets} kind="audio" onChange={(v) => set("asset", { asset: v })} />
      <Span start={mu.start} end={mu.end} set={set} />
      <Num label={t("fileOffset")} value={mu.offset} min={0} step={0.1} onChange={(v) => set("offset", { offset: Math.max(0, v) })} />
      <Range label={t("volume")} min={0} max={1} step={0.01} value={mu.volume} format={pct} onChange={(v) => set("volume", { volume: v })} />
      <Range label={t("voiceVolume")} min={0} max={1.5} step={0.01} value={m.voice_volume} format={pct}
             onChange={(v) => edit("voice", { type: "setVoiceVolume", value: v })} />
      <Remove onClick={() => { dispatch({ type: "removeItem", key: "music", index }); onSelect(null); }} />
    </>
  );
}

function OverlayPanel({ montage: m, index, dispatch, edit, onSelect }: Props & { index: number }) {
  const { t } = useInspector();
  const o = m.overlays?.[index];
  if (!o) return <Gone />;
  const set = (key: string, patch: Partial<typeof o>) => edit(`overlay${index}.${key}`, { type: "updateItem", key: "overlays", index, patch });
  return (
    <>
      <h3>{o.asset ? t("overlayImage") : t("overlay")}</h3>
      {o.asset && <p className="muted" title={o.asset}>{t("overlayFile", { name: o.asset })}</p>}
      <Span start={o.start} end={o.end} set={set} />
      <Num label={t("fade")} value={o.fade ?? 0} min={0} max={3} step={0.1}
           onChange={(v) => edit(`overlay${index}.fade`, overlayFade(index, v))} />
      <p className="muted">{o.asset ? t("overlayImageHelp") : t("overlayHelp")}</p>
      <Remove onClick={() => { dispatch({ type: "removeItem", key: "overlays", index }); onSelect(null); }} />
    </>
  );
}
