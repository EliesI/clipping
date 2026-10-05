"use client";
// Timeline à pistes, façon Opus Clip : lecture et zoom dans sa barre ; règle, cadrage, vidéo (vignettes, forme d'onde
// du son et bornes In / Out), cuts, puis bandeaux, B-roll, musique et mots seulement s'ils servent.
// Cliquer sur la règle déplace la tête de lecture ; glisser un bloc (ou ses poignées) le déplace ou le redimensionne.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { Dispatch, PointerEvent as ReactPointerEvent, ReactNode } from "react";
import { useTranslations } from "next-intl";
import { ChevronDown, ChevronUp, Combine, Captions, Keyboard, Magnet, Maximize2, Scissors, Trash2, ZoomIn, ZoomOut } from "lucide-react";
import { useTimelineMedia } from "@/lib/useTimelineMedia";
import type { HistoryAction } from "@/lib/montage";
import { focusOriginListeners } from "@/lib/shortcuts";
import { LONG_PRESS_MS, TRACKS, boxSelect, buildItems, idsOf, selCount, snapPoints, snapShift, snapTo, splitAt, deleteSelection, mergeSelection, selectItem, selectTrack, touchStep, dragAction,
  dragLimits, dragResult, toPx, toTime, viewRange } from "@/lib/timeline";
import type { DragLimits, SelectMode, Selection, Track, TrackItem } from "@/lib/timeline";

const isSelected = (sel: Selection, track: Track, id: string) => idsOf(sel, track).includes(id);
import { effectiveLayout } from "@/lib/layout";
import type { EditorData, Montage, Phrase } from "@/lib/types";
import { assetKind, newBand, newBroll, newMusic } from "@/lib/panels";
import { phraseText } from "@/lib/phrases";
import { useMsg } from "./useMsg";

export type { Selection } from "@/lib/timeline";

interface Props { data: EditorData; montage: Montage; time: number; onSeek: (t: number) => void;
  dispatch: Dispatch<HistoryAction>; selected: Selection; onSelect: (s: Selection) => void;
  /** Signale le début et la fin d'un glisser d'élément (l'éditeur ignore alors annuler / rétablir). */
  onDragChange?: (dragging: boolean) => void;
  /** Clic droit sur la timeline : menu d'actions à cet endroit (instant cliqué, sélection mise à jour). */
  onMenu?: (at: { x: number; y: number; time: number; sel: Selection }) => void;
  /** Lecture (au centre de la barre de la timeline). */
  transport?: ReactNode;
  /** Phrases du rendu : mini-sous-titres sur la piste vidéo. */
  phrases?: Phrase[] | null; }

/** Type des données glissées depuis le panneau Médias (fichier importé ou bandeau). */
export const DRAG_MIME = "application/x-clipy-media";

/** Pistes toujours affichées ; les autres seulement si elles ont des blocs (les mots : sur demande). */
const ALWAYS: Track[] = ["framing", "clip", "cuts"];


type Mode = "move" | "start" | "end";
// `last` : bornes envoyées en dernier (au départ celles de l'élément) ; `pushed` : une entrée d'historique existe déjà
type Drag = { kind: "scrub" } | { kind: "item"; item: TrackItem; mode: Mode | null; x0: number; limits: DragLimits;
  last: TrackItem; pushed: boolean }
  // lasso : clic maintenu hors des blocs puis glisser, rectangle libre sur toutes les pistes ; `base` : sélection de
  // départ (Maj/Ctrl : on y ajoute) ; x0, y0 : point de départ (coordonnées de l'écran)
  | { kind: "box"; x0: number; y0: number; add: boolean; base: Selection; moved: boolean };

export default function Timeline({ data, montage, time, onSeek, dispatch, selected, onSelect, onDragChange, onMenu, transport, phrases }: Props) {
  const t = useTranslations("editor");
  const tm = useMsg();
  const [pxPerSec, setPxPerSec] = useState(60);
  const scrollRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const [box, setBox] = useState<{ left: number; top: number; width: number; height: number } | null>(null);
  const view = viewRange(data, montage);
  const items = useMemo(() => buildItems(data, montage), [data, montage]);
  const width = (view[1] - view[0]) * pxPerSec;
  const [collapsed, setCollapsed] = useState(false);
  // magnétisme : les bords et la tête de lecture s'aimantent (8 px) ; Alt pendant le glisser le suspend
  const [magnet, setMagnet] = useState(true);
  const snapTol = 8 / pxPerSec;
  const ta = useTranslations("editor.add");
  const [dropAt, setDropAt] = useState<number | null>(null);
  const [showWords, setShowWords] = useState(false);
  const { strip, wave } = useTimelineMedia(data.clip.id, view, data.source_available && !collapsed);
  // pistes affichées, dans l'ordre ; la vidéo est plus haute (vignettes et forme d'onde)
  const shown = TRACKS.filter((tr) => ALWAYS.includes(tr) || (tr === "words" ? showWords : items.some((i) => i.track === tr)));
  const rowTop = (r: number) => {
    const before = shown.slice(0, r), video = before.filter((tr) => tr === "clip").length;
    return `calc(var(--ruler-h) + var(--track-h) * ${before.length - video} + var(--video-h) * ${video})`;
  };
  const rowH = (tr: Track) => (tr === "clip" ? "var(--video-h)" : "var(--track-h)");
  const totalH = rowTop(shown.length);
  const x = (t: number) => toPx(t, view, pxPerSec);

  // la vue s'élargit quand on tire le début du clip vers la gauche : on compense le défilement
  // pour que le contenu ne glisse pas sous le pointeur
  const prevStart = useRef(view[0]);
  useLayoutEffect(() => {
    const sc = scrollRef.current;
    if (sc && prevStart.current !== view[0]) sc.scrollLeft += (prevStart.current - view[0]) * pxPerSec;
    prevStart.current = view[0];
  }, [view[0], pxPerSec]);   // eslint-disable-line react-hooks/exhaustive-deps

  // la tête de lecture reste visible (lecture, ou position demandée hors de l'écran)
  const head = x(time);
  useLayoutEffect(() => {
    const sc = scrollRef.current;
    if (!sc || drag.current) return;
    if (head < sc.scrollLeft || head > sc.scrollLeft + sc.clientWidth - 40) sc.scrollLeft = head - 80;
  }, [head]);

  // au premier affichage, le début du clip à gauche de l'écran
  useLayoutEffect(() => {
    const sc = scrollRef.current;
    if (sc) sc.scrollLeft = Math.max(0, toPx(montage.trim.start, view, pxPerSec) - 80);
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  // Ctrl + molette : zoom autour du pointeur (l'instant sous la souris reste en place)
  const zoomRef = useRef({ pxPerSec, view });
  useEffect(() => { zoomRef.current = { pxPerSec, view }; });
  const wheelRef = useCallback((el: HTMLDivElement | null) => {
    if (!el) return;
    const wheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      const { pxPerSec: px, view: v } = zoomRef.current;
      const rect = el.getBoundingClientRect(), local = e.clientX - rect.left;
      const at = v[0] + (el.scrollLeft + local) / px;
      const next = Math.min(400, Math.max(20, Math.round(px * (e.deltaY < 0 ? 1.25 : 0.8))));
      setPxPerSec(next);
      requestAnimationFrame(() => { el.scrollLeft = (at - v[0]) * next - local; });
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, []);
  const scrollCb = useCallback((el: HTMLDivElement | null) => { scrollRef.current = el; return wheelRef(el); }, [wheelRef]);
  const fit = () => {
    const sc = scrollRef.current;
    if (!sc) return;
    const len = montage.trim.end - montage.trim.start;
    const next = Math.min(400, Math.max(20, Math.floor((sc.clientWidth - 48) / Math.max(1, len))));
    setPxPerSec(next);
    requestAnimationFrame(() => { sc.scrollLeft = (montage.trim.start - view[0]) * next - 24; });
  };

  const timeAt = (clientX: number) => {
    const rect = contentRef.current!.getBoundingClientRect();
    return Math.min(view[1], Math.max(view[0], toTime(clientX - rect.left, view, pxPerSec)));
  };

  // Démarre l'action d'un appui sur la règle ou un bloc. `drag` : glisser (capture du pointeur) ; sinon simple
  // appui tactile relâché tôt : déplacement de la tête de lecture ou sélection, sans rien déplacer.
  const begin = (target: HTMLElement, clientX: number, pointerId: number, dragging: boolean, mode: SelectMode = "single") => {
    const capture = () => { try { contentRef.current?.setPointerCapture(pointerId); } catch { /* pointeur déjà relâché */ } };
    if (target.closest(".ruler")) {
      if (dragging) { drag.current = { kind: "scrub" }; capture(); }
      onSeek(timeAt(clientX));
      return;
    }
    const el = target.closest<HTMLElement>(".item");
    if (!el) return;
    const item = items.find((i) => i.track === el.dataset.track && i.id === el.dataset.id);
    if (!item) return;
    onSelect(selectItem(selected, item, mode, items));
    if (mode !== "single") return;             // Maj/Ctrl+clic : sélection seulement, pas de glisser
    if (dragging) {
      const mode: Mode = target.classList.contains("h-start") ? "start" : target.classList.contains("h-end") ? "end" : "move";
      // plan automatique : rien ne bouge ; morceau du clip coupé : seulement ses bords extérieurs
      const fixed = (item.track === "framing" && item.kind === "auto") || (item.kind === "piece" && mode === "move");
      drag.current = { kind: "item", item, mode: fixed ? null : mode, x0: clientX,
        limits: dragLimits(item, data, montage), last: item, pushed: false };
      if (!fixed) onDragChange?.(true);
      capture();
    }
    if (item.track !== "clip") onSeek(Math.max(item.start, montage.trim.start));
  };

  // Au doigt, le glisser n'est armé qu'après un appui long immobile (touchStep) : un balayage fait défiler la
  // timeline (défilement natif, touch-action: pan-x pan-y) sans déplacer de mot ni de borne.
  const pending = useRef<{ target: HTMLElement; x: number; y: number; t0: number; pointerId: number;
    timer: ReturnType<typeof setTimeout> } | null>(null);
  const cancelPending = () => { if (pending.current) clearTimeout(pending.current.timer); pending.current = null; };
  useEffect(() => cancelPending, []);
  // glisser armé : le défilement natif est bloqué (écouteur non passif, React n'en pose pas)
  useEffect(() => {
    const el = contentRef.current;
    if (!el) return;
    const block = (e: TouchEvent) => { if (drag.current) e.preventDefault(); };
    el.addEventListener("touchmove", block, { passive: false });
    return () => el.removeEventListener("touchmove", block);
  }, []);

  const onPointerDown = (ev: ReactPointerEvent<HTMLDivElement>) => {
    if (ev.button !== 0) return;
    const target = ev.target as HTMLElement;
    // souris sur une piste, hors des blocs : lasso de sélection (au doigt, la piste défile)
    if (target.closest(".track") && !target.closest(".item") && ev.pointerType !== "touch") {
      drag.current = { kind: "box", x0: ev.clientX, y0: ev.clientY, add: ev.shiftKey || ev.ctrlKey || ev.metaKey,
        base: selected, moved: false };
      try { contentRef.current?.setPointerCapture(ev.pointerId); } catch { /* pointeur déjà relâché */ }
      return;
    }
    if (!target.closest(".ruler, .item")) return;
    if (ev.pointerType === "touch") {
      cancelPending();
      const p = { target, x: ev.clientX, y: ev.clientY, t0: performance.now(), pointerId: ev.pointerId,
        timer: setTimeout(() => {
          if (pending.current !== p) return;
          pending.current = null;
          begin(p.target, p.x, p.pointerId, true);
        }, LONG_PRESS_MS) };
      pending.current = p;
      return;
    }
    begin(target, ev.clientX, ev.pointerId, true, ev.shiftKey ? "range" : ev.ctrlKey || ev.metaKey ? "toggle" : "single");
  };

  const onContextMenu = (ev: React.MouseEvent<HTMLDivElement>) => {
    if (!onMenu) return;
    ev.preventDefault();
    const el = (ev.target as HTMLElement).closest<HTMLElement>(".item");
    const at = timeAt(ev.clientX);
    let sel = selected;
    if (el) {   // bloc cliqué : il rejoint la sélection (ou la remplace s'il n'en fait pas partie)
      const track = el.dataset.track as Track;
      const id = el.dataset.id!;
      if (!isSelected(selected, track, id)) sel = { track, id, ids: [id] };
    } else sel = null;
    if (sel !== selected) onSelect(sel);
    onSeek(Math.min(Math.max(at, view[0]), view[1]));
    onMenu({ x: ev.clientX, y: ev.clientY, time: at, sel });
  };

  const onPointerMove = (ev: ReactPointerEvent<HTMLDivElement>) => {
    const p = pending.current;
    if (p) {
      if (touchStep(performance.now() - p.t0, ev.clientX - p.x, ev.clientY - p.y) === "scroll") cancelPending();
      return;
    }
    const d = drag.current;
    if (!d) return;
    if (d.kind === "scrub") {
      const t0 = timeAt(ev.clientX);
      onSeek(magnet && !ev.altKey ? snapTo(t0, snapPoints(items, montage, NaN), snapTol) ?? t0 : t0);
      return;
    }
    if (d.kind === "box") {
      if (!d.moved && Math.hypot(ev.clientX - d.x0, ev.clientY - d.y0) < 4) return;   // simple clic : pas un lasso
      d.moved = true;
      const content = contentRef.current!, c = content.getBoundingClientRect();
      const l = Math.min(d.x0, ev.clientX), r = Math.max(d.x0, ev.clientX);
      const t = Math.min(d.y0, ev.clientY), b = Math.max(d.y0, ev.clientY);
      setBox({ left: l - c.left, top: t - c.top, width: r - l, height: b - t });
      // seulement les blocs entièrement dans le rectangle
      const hits = [...content.querySelectorAll<HTMLElement>(".item")].filter((el) => {
        const e = el.getBoundingClientRect();
        return e.left >= l && e.right <= r && e.top >= t && e.bottom <= b;
      }).map((el) => ({ track: el.dataset.track as Track, id: el.dataset.id! }));
      onSelect(boxSelect(hits, d.base, d.add));
      return;
    }
    if (!d.mode) return;
    let dt = (ev.clientX - d.x0) / pxPerSec;
    if (magnet && !ev.altKey) {   // le bord tiré (ou le plus proche en déplacement) s'aimante aux autres
      const raw = dragResult(d.item, d.mode, dt, d.limits.range, d.limits.len);
      dt += snapShift(raw, d.mode, snapPoints(items, montage, time, d.item), snapTol);
    }
    const { start, end } = dragResult(d.item, d.mode, dt, d.limits.range, d.limits.len);
    // comparé aux dernières bornes envoyées : rien si elles n'ont pas bougé
    const action = dragAction(d.last, montage, start, end);
    if (!action) return;
    // le premier mouvement crée l'entrée d'historique, les suivants la remplacent : un glisser = une annulation
    dispatch({ ...action, merge: d.pushed });
    d.last = { ...d.last, start, end };
    d.pushed = true;
  };

  const endDrag = () => {
    const d = drag.current;
    if (d?.kind === "box") {
      if (!d.moved && !d.add) onSelect(null);      // clic sur une piste vide : plus rien de sélectionné
      setBox(null);
    }
    if (drag.current?.kind === "item" && drag.current.mode) onDragChange?.(false);
    drag.current = null;
  };
  const onPointerUp = () => {
    const p = pending.current;
    // appui tactile court et immobile : sélection ou déplacement de la tête de lecture, sans glisser
    if (p) { cancelPending(); begin(p.target, p.x, p.pointerId, false); return; }
    endDrag();
  };
  // le navigateur reprend la main (défilement) : appui abandonné
  const onPointerCancel = () => { cancelPending(); endDrag(); };

  const step = pxPerSec >= 120 ? 1 : pxPerSec >= 50 ? 2 : 5;
  const ticks: number[] = [];
  for (let c = Math.ceil((view[0] - montage.trim.start) / step) * step; montage.trim.start + c < view[1]; c += step) ticks.push(c);

  // libellé affiché d'un bloc : texte du montage tel quel, ou libellé de l'interface traduit (✎ : cadrage retouché)
  const merge = mergeSelection(selected, items, montage,
    { stackSpans: data.stack_spans, autoGame: effectiveLayout(data, montage).kind === "game" });
  const remove = deleteSelection(selected, items, montage);
  const split = splitAt(data.plan, montage, selected, time);

  const labelOf = (it: TrackItem) => it.labelKey
    ? `${tm({ key: it.labelKey })}${it.edited ? " ✎" : ""}` : it.label;

  // vignettes posées tous les `tile` px, chacune l'image de la seconde qui tombe sous elle
  const tile = strip ? Math.max(24, strip.frameW * 32 / strip.frameH) : 0;
  const tiles: { left: number; k: number }[] = [];
  if (strip) for (let px = 0; px < width; px += tile) {
    const k = Math.min(strip.n - 1, Math.max(0, Math.floor(toTime(px + tile / 2, view, pxPerSec) - strip.lo)));
    tiles.push({ left: px, k });
  }
  const wavePath = wave && wave.peaks.length ? (() => {
    const x0 = x(wave.start), step = pxPerSec / wave.rate;
    const top = wave.peaks.map((v, k) => `${(x0 + k * step).toFixed(1)},${(50 - v / 2).toFixed(1)}`);
    const bottom = wave.peaks.map((v, k) => `${(x0 + k * step).toFixed(1)},${(50 + v / 2).toFixed(1)}`).reverse();
    return `M${top.join("L")}L${bottom.join("L")}Z`;
  })() : null;

  return (
    <section className="timeline" aria-label={t("timeline.label")} data-collapsed={collapsed || undefined}>
      <div className="tl-toolbar">
        <div className="tl-actions" role="toolbar" aria-label={t("timeline.actions")}>
          <button type="button" className="tl-btn" onClick={() => setCollapsed((c) => !c)}
                  title={collapsed ? t("timeline.show") : t("timeline.hide")} aria-expanded={!collapsed}>
            {collapsed ? <ChevronUp aria-hidden="true" /> : <ChevronDown aria-hidden="true" />}
            <span className="tl-btn-label">{collapsed ? t("timeline.show") : t("timeline.hide")}</span>
          </button>
          <button type="button" className="tl-btn tl-icon" title={t("timeline.splitHint")} aria-label={t("timeline.split")}
                  disabled={!split} onClick={() => { if (split) { dispatch(split); if (selected) onSelect(null); } }}>
            <Scissors aria-hidden="true" />
          </button>
          <button type="button" className="tl-btn tl-icon" title={remove ? t("timeline.deleteHint") : t("timeline.deleteOff")}
                  aria-label={t("timeline.delete")} disabled={!remove} onClick={() => { if (remove) { dispatch(remove); onSelect(null); } }}>
            <Trash2 aria-hidden="true" />
          </button>
          <button type="button" className="tl-btn tl-icon" title={merge ? t("timeline.mergeHint") : t("timeline.mergeOff")}
                  aria-label={t("timeline.merge")} disabled={!merge} onClick={() => { if (merge) { dispatch(merge); onSelect(null); } }}>
            <Combine aria-hidden="true" />
          </button>
          <button type="button" className="tl-btn tl-icon" aria-pressed={magnet} title={t("timeline.magnetHint")}
                  aria-label={t("timeline.magnet")} onClick={() => setMagnet((v) => !v)}>
            <Magnet aria-hidden="true" />
          </button>
          <button type="button" className="tl-btn tl-icon" aria-pressed={showWords} title={t("timeline.wordsHint")}
                  aria-label={t("timeline.words")} onClick={() => setShowWords((v) => !v)}>
            <Captions aria-hidden="true" />
          </button>
          <span className="tl-btn tl-icon tl-keys" tabIndex={0} role="note" title={t("hint")} aria-label={t("hint")}>
            <Keyboard aria-hidden="true" />
          </span>
          {selCount(selected) > 1 && <span className="tl-count">{t("timeline.selectedCount", { n: selCount(selected) })}</span>}
        </div>
        <div className="tl-transport">{transport}</div>
        <div className="tl-zoom" title={t("timeline.zoomHint")}>
          <button type="button" className="tl-btn tl-icon" aria-label={t("timeline.zoomOut")}
                  onClick={() => setPxPerSec((v) => Math.max(20, Math.round(v / 1.5)))}><ZoomOut aria-hidden="true" /></button>
          <input type="range" className="ed-range" min={20} max={400} value={pxPerSec} aria-label={t("timeline.zoom")}
                 onChange={(e) => setPxPerSec(Number(e.target.value))} />
          <button type="button" className="tl-btn tl-icon" aria-label={t("timeline.zoomIn")}
                  onClick={() => setPxPerSec((v) => Math.min(400, Math.round(v * 1.5)))}><ZoomIn aria-hidden="true" /></button>
          <button type="button" className="tl-btn tl-icon" aria-label={t("timeline.fit")} title={t("timeline.fit")} onClick={fit}>
            <Maximize2 aria-hidden="true" />
          </button>
        </div>
      </div>
      {!collapsed && (
      <div className="tl-body">
        <div className="tl-labels" style={{ height: totalH }}>
          <div />
          {shown.map((track) => (
            <button type="button" key={track} className="tl-track-name" style={{ height: rowH(track) }}
                    title={`${t(`trackHints.${track}`)} — ${t("timeline.selectTrack")}`}
                    onClick={() => onSelect(selectTrack(track, items))}>{t(`tracks.${track}`)}</button>
          ))}
        </div>
        {/* zone défilante atteignable au clavier (axe : scrollable-region-focusable) ; les flèches la font défiler
            quand elle a le focus clavier (Tab), pas après un clic (image par image) */}
        <div className="tl-scroll" ref={scrollCb} data-scroll-x data-arrow-scroll tabIndex={0} role="group"
             aria-label={t("timeline.label")} onPointerDownCapture={focusOriginListeners.pointerdown}
             onFocus={focusOriginListeners.focus} onBlur={focusOriginListeners.blur}>
          <div className="tl-content" ref={contentRef} style={{ width, height: totalH }}
               onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={onPointerCancel}
               onContextMenu={onContextMenu}
               onDragOver={(e) => {
                 if (!e.dataTransfer.types.includes(DRAG_MIME)) return;
                 e.preventDefault(); e.dataTransfer.dropEffect = "copy"; setDropAt(timeAt(e.clientX));
               }}
               onDragLeave={() => setDropAt(null)}
               onDrop={(e) => {
                 const raw = e.dataTransfer.getData(DRAG_MIME);
                 setDropAt(null);
                 if (!raw) return;
                 e.preventDefault();
                 const at = Math.min(Math.max(timeAt(e.clientX), montage.trim.start), montage.trim.end - 0.5);
                 const { kind, asset } = JSON.parse(raw) as { kind: "band" | "asset"; asset?: string };
                 if (kind === "band") {
                   dispatch({ type: "addItem", key: "bands", item: newBand(at, montage.trim, ta("bandDefault")) });
                   onSelect({ track: "bands", id: String(montage.bands.length), ids: [String(montage.bands.length)] });
                 } else if (asset && assetKind(asset) === "audio") {
                   dispatch({ type: "addItem", key: "music", item: newMusic(asset, null, at, montage.trim) });
                   onSelect({ track: "music", id: String(montage.music.length), ids: [String(montage.music.length)] });
                 } else if (asset) {
                   dispatch({ type: "addItem", key: "broll", item: newBroll(asset, null, at, montage.trim) });
                   onSelect({ track: "broll", id: String(montage.broll.length), ids: [String(montage.broll.length)] });
                 }
               }}>
            <div className="ruler" style={{ width }} title={t("timeline.ruler")}>
              {ticks.map((c) => <div key={c} className="tick" style={{ left: x(montage.trim.start + c) }}>{t("timeline.tick", { s: c })}</div>)}
              {(data.beats ?? []).filter((b) => b.t >= view[0] && b.t <= view[1]).map((b, i) => (
                <span key={`beat${i}`} className="tl-beat" data-kind={b.kind} title={b.detail || b.kind}
                      style={{ left: x(b.t), height: `${Math.round(30 + 70 * Math.min(1, b.strength))}%` }} />
              ))}
              {(montage.markers ?? []).map((mk) => (
                <button key={`mk${mk}`} type="button" className="tl-marker" style={{ left: x(mk) }} title={t("timeline.marker")}
                        aria-label={t("timeline.marker")}
                        onPointerDown={(e) => { e.stopPropagation(); onSeek(mk); }}
                        onDoubleClick={(e) => { e.stopPropagation();
                          dispatch({ type: "setMarkers", markers: (montage.markers ?? []).filter((v) => v !== mk) }); }} />
              ))}
            </div>
            {shown.map((track, r) => (
              <div key={track} className="track" data-track={track} style={{ top: rowTop(r), height: rowH(track), width }}>
                {track === "clip" && (
                  <div className="tl-media" aria-hidden="true">
                    <div className="tl-strip">
                      {strip && tiles.map(({ left, k }) => (
                        <span key={left} style={{ left, width: tile, backgroundImage: `url(${strip.url})`,
                          backgroundSize: `${(strip.n * tile).toFixed(1)}px 100%`, backgroundPosition: `${(-k * tile).toFixed(1)}px 0` }} />
                      ))}
                    </div>
                    <div className="tl-captions">
                      {(phrases ?? []).map((ph) => (
                        <span key={ph.words[0]} style={{ left: x(ph.start), width: Math.max(8, (ph.end - ph.start) * pxPerSec) }}>
                          {phraseText(data, montage, ph)}
                        </span>
                      ))}
                    </div>
                    {wavePath && (
                      <svg className="tl-wave" width={width} height="100%" viewBox={`0 0 ${width} 100`} preserveAspectRatio="none">
                        <path d={wavePath} />
                      </svg>
                    )}
                  </div>
                )}
                {items.filter((it) => it.track === track).map((it) => {
                  const cls = ["item", it.track, it.kind === "hidden" && "hidden", it.kind === "auto" && "auto",
                    it.edited && "edited", isSelected(selected, it.track, it.id) && "selected"];
                  const label = labelOf(it);
                  return (
                    <div key={it.id} className={cls.filter(Boolean).join(" ")} data-track={it.track} data-id={it.id}
                         style={{ left: x(it.start), width: Math.max(4, (it.end - it.start) * pxPerSec) }}
                         title={it.kind === "auto" ? t("timeline.autoShot", { label }) : label}>
                      {it.resizable && !it.noStart && <span className="h h-start" title={t("timeline.handleStart")} />}
                      {it.track === "clip" ? null : label}
                      {it.resizable && !it.noEnd && <span className="h h-end" title={t("timeline.handleEnd")} />}
                    </div>
                  );
                })}
              </div>
            ))}
            {(montage.cuts ?? []).map((c, i) => (
              <div key={`cut${i}`} className="cut-zone" style={{ left: x(c.start), width: Math.max(2, (c.end - c.start) * pxPerSec) }} />
            ))}
            {box && <div className="tl-box" style={box} />}
            <div className="outside" style={{ left: 0, width: x(montage.trim.start) }} />
            <div className="outside" style={{ left: x(montage.trim.end), width: Math.max(0, width - x(montage.trim.end)) }} />
            {dropAt !== null && <div className="tl-drop" style={{ left: x(dropAt) }} />}
            <div className="playhead" style={{ left: head }} />
          </div>
        </div>
      </div>
      )}
    </section>
  );
}
