"use client";
// Calque d'édition posé sur l'aperçu : cliquer un élément le sélectionne (cadre, poignées, barre flottante), on le
// glisse, le redimensionne, on édite son texte sur place. Les textes bougent tout de suite (ASS décalé localement,
// `onLive`) ; le montage n'est modifié qu'au lâcher, en une seule annulation. Les zones de la mise en page et les
// incrustations se déplacent et se redimensionnent en direct (un geste = une annulation).
import { useEffect, useEffectEvent, useMemo, useRef, useState, type Dispatch, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { AlignCenterHorizontal, Blend, BringToFront, Crop, Droplet, Eye, EyeOff, LayoutTemplate, LocateFixed, Minus, PanelTop,
  Pencil, Plus, SendToBack, Square, Trash2, Webcam, X } from "lucide-react";
import { composeAt, OUT_H, OUT_W, type Composed } from "@/lib/compose";
import type { Action, HistoryAction } from "@/lib/montage";
import { DEFAULT_COLORS, DEFAULT_HIGHLIGHT, styleValue, titleBar } from "@/lib/panels";
import { rewritePhrase, wordText } from "@/lib/phrases";
import { segmentAt } from "@/lib/reframe";
import { assName, bandIndex, bumpSize, camHeight, centerAction, elementKind, elementsAt, hit, imageEdit, moveRect,
  removeElement, resizeScale, subAt, textEdit, titleField, CENTER, type Boxes, type ElementId, type Rect,
  type StageElement } from "@/lib/stage";
import type { EditorData, FontInfo, Montage } from "@/lib/types";
import { boundaryAction, moveDst, overlayFade, overlayIndex, overlayOrder, overlayZoom, resizeDst, stackedPairs, zoneBackground,
  zoneDst, zoneIndex, zoneOrder, zonePan, zoneRemove, zoneReset, zoneSource, type Guides } from "@/lib/zones";

export interface Live { name: string; dx: number; dy: number; scale: number }

interface Props {
  data: EditorData; montage: Montage; boxes: Boxes | null; band: number;
  /** Instant source (tête de lecture) et instant du clip rendu (passages coupés retirés). */
  time: number; outTime: number; readOnly: boolean;
  dispatch: Dispatch<HistoryAction>;
  /** Retouches successives d'un même geste fusionnées en une annulation ; `endEdit` clôt le geste. */
  edit: (key: string, a: Action) => void; endEdit: () => void;
  onLive: (live: Live | null) => void;
  /** Décalage local en attente de l'ASS du serveur. */
  live: Live | null;
  onPause: () => void; onReframe: () => void; onCam: () => void;
  /** Sélecteur de la source d'une zone ou d'une incrustation (double-clic, Entrée). */
  onSource?: (id: ElementId) => void;
  /** Taille (px) des images importées des incrustations, quand elle est connue (zoom à la molette). */
  imageSizes?: Record<string, number[]>;
  /** Menu de mise en page de l'image (barre contextuelle de l'image). */
  layoutMenu?: ReactNode;
  /** Élément sélectionné et élément dont le texte est édité sur place (tenus par l'éditeur : la barre contextuelle,
   *  au-dessus de l'aperçu, agit sur la même sélection). */
  selected: ElementId | null; onSelect: (id: ElementId | null) => void;
  editing: ElementId | null; onEditing: (id: ElementId | null) => void;
}

type Pt = [number, number];
type Drag =
  | { mode: "move" | "resize"; el: StageElement; from: Pt; dx: number; dy: number; scale: number; moved: boolean }
  | { mode: "pan"; el: StageElement; from: Pt; base: Montage; moved: boolean }
  | { mode: "boundary"; from: Pt; camH: number; base: Montage; moved: boolean }
  // zones et incrustations : composition et autres zones (aimantation) figées au début du geste
  | { mode: "zmove" | "zresize"; el: StageElement; corner: readonly [number, number]; from: Pt; base: Montage; c: Composed;
      others: number[][]; moved: boolean }
  | { mode: "zbound"; top: number; bottom: number; y0: number; from: Pt; base: Montage; c: Composed; moved: boolean }
  // deux doigts : zoom de l'image, ou taille d'un texte
  | { mode: "pinch"; el: StageElement; from: Pt; base: Montage; dist0: number; scale: number; moved: boolean };

const HANDLES = [[0, 0], [1, 0], [0, 1], [1, 1]] as const;
const BOUNDARY_PX = 14;   // tolérance (px de sortie) pour attraper une limite entre deux zones
const ZOOM_STEP = 1.1;
const dstOf = (r: Rect) => [Math.round(r[0]), Math.round(r[1]), Math.round(r[2] - r[0]), Math.round(r[3] - r[1])];

export default function StageOverlay(p: Props) {
  const { data, montage: m, boxes, band, time, outTime, readOnly, dispatch, edit, endEdit, onLive } = p;
  const t = useTranslations("editor.stage");
  const ref = useRef<HTMLDivElement>(null);
  const { selected, editing } = p;
  const setSelected = p.onSelect, setEditing = p.onEditing;
  const [hover, setHover] = useState<ElementId | null>(null);
  const [cursor, setCursor] = useState("default");
  const [guides, setGuides] = useState<Guides | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const pointers = useRef(new Map<number, [number, number]>());   // doigts posés (pincer)
  // largeur affichée de l'aperçu (px écran) : px de sortie → px écran
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.getBoundingClientRect().width));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const composed = useMemo(() => composeAt(data, m, time, band), [data, m, time, band]);
  const elements = useMemo(() => elementsAt(data, m, boxes, outTime, composed), [data, m, boxes, outTime, composed]);
  const byId = (id: ElementId | null) => elements.find((e) => e.id === id) ?? null;
  // un élément qui disparaît (bandeau supprimé, fin de son temps) n'est plus montré comme sélectionné
  const sel = byId(selected);
  const editingEl = byId(editing);
  const k = width ? width / OUT_W : 1;
  const toOut = (e: { clientX: number; clientY: number }): Pt => {
    const r = ref.current!.getBoundingClientRect();
    return [(e.clientX - r.left) * OUT_W / r.width, (e.clientY - r.top) * OUT_H / r.height];
  };
  // limites glissables : webcam / jeu (cam_h) tant que la mise en page n'est pas figée, sinon entre zones empilées
  const camH = composed?.mode === "camsplit" && !composed.zoned ? composed.cam!.camH : null;
  const pairs = useMemo(() => (composed && camH === null ? stackedPairs(composed.scene.placements.map((pl) => pl.dst)) : []),
    [composed, camH]);
  const boundaryAt = (y: number) => camH !== null ? (Math.abs(y - camH) <= BOUNDARY_PX ? { top: -1, bottom: -1, y: camH } : null)
    : pairs.map(([top, bottom, by]) => ({ top, bottom, y: by })).find((b) => Math.abs(y - b.y) <= BOUNDARY_PX) ?? null;
  const handleAt = (x: number, y: number) => {
    if (!sel || readOnly) return -1;
    const r = 18 / k;   // poignée de 18 px écran, en px de sortie
    return HANDLES.findIndex(([hx, hy]) => Math.abs(x - sel.rect[hx * 2]) <= r && Math.abs(y - sel.rect[1 + hy * 2]) <= r);
  };
  const isFullBand = (id: ElementId) => bandIndex(id) >= 0 && !!m.bands[bandIndex(id)]?.full_width;
  // zone sur toute la largeur : glisser recadre l'image dedans (elle ne peut pas bouger de côté) ; sinon on la déplace
  const pans = (el: StageElement) => el.kind === "zone" && !!composed && el.rect[0] <= 0 && el.rect[2] >= OUT_W
    && (composed.zoned || (el.role !== "cam" && composed.mode !== "fit"));
  const othersOf = (id: ElementId) => elements.filter((e) => e.kind !== "text" && e.id !== id).map((e) => dstOf(e.rect));

  /** Image d'une zone recadrée (dx, dy) ou zoomée : réglages du segment tant que la mise en page est automatique. */
  function panAction(base: Montage, i: number, dx: number, dy: number, zoom = 1): Action | null {
    const c = composeAt(data, base, time, band);
    if (!c) return null;
    if (c.zoned) return zonePan(data, base, c, i, dx, dy, zoom);
    const role = c.scene.placements[i]?.role;
    const target = segmentAt(data, base, time);
    if (!role || role === "cam" || !target) return null;
    const framing = imageEdit(data, base, c, target, role === "p1" ? 1 : 0, dx, dy, zoom);
    return framing ? { type: "setFraming", framing } : null;
  }
  /** Destination d'une zone ou d'une incrustation (montage de départ du geste). */
  function dstAction(el: StageElement, base: Montage, c: Composed, dst: number[]): Action | null {
    if (el.kind === "overlay") return { type: "updateItem", key: "overlays", index: overlayIndex(el.id), patch: { dst } };
    return zoneDst(data, base, c, zoneIndex(el.id), dst);
  }
  const zoomAction = (el: StageElement, base: Montage, s: number) => {
    if (el.kind !== "overlay") return panAction(base, zoneIndex(el.id), 0, 0, s);
    const i = overlayIndex(el.id), asset = base.overlays?.[i]?.asset;
    return overlayZoom(data, base, i, s, asset ? p.imageSizes?.[asset] : null);
  };

  function onPointerDown(e: React.PointerEvent) {
    if (editing && !editingEl) setEditing(null);   // élément édité disparu (fin de son temps) : édition abandonnée
    if (readOnly || e.button !== 0 || editingEl) return;
    const pt = toOut(e);
    ref.current?.focus({ preventScroll: true });
    if (pointers.current.size === 1 && drag && (drag.mode === "pan" || drag.mode === "move" || drag.mode === "zmove")) {
      pointers.current.set(e.pointerId, pt);
      const [a, b] = [...pointers.current.values()];
      onLive(null);
      setDrag({ mode: "pinch", el: drag.el, from: pt, base: "base" in drag ? drag.base : m,
                dist0: Math.max(10, Math.hypot(a[0] - b[0], a[1] - b[1])), scale: 1, moved: false });
      (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
      return;
    }
    const handle = handleAt(...pt);
    const el = hit(elements, ...pt);
    const bound = el?.kind === "overlay" ? null : boundaryAt(pt[1]);
    if (handle >= 0 && sel!.kind === "text") {
      p.onPause();
      setDrag({ mode: "resize", el: sel!, from: pt, dx: 0, dy: 0, scale: 1, moved: false });
    } else if (handle >= 0 && composed) {
      setDrag({ mode: "zresize", el: sel!, corner: HANDLES[handle], from: pt, base: m, c: composed, others: othersOf(sel!.id), moved: false });
    } else if (bound && bound.top < 0) {
      setDrag({ mode: "boundary", from: pt, camH: camH!, base: m, moved: false });
    } else if (bound && composed) {
      setDrag({ mode: "zbound", top: bound.top, bottom: bound.bottom, y0: bound.y, from: pt, base: m, c: composed, moved: false });
    } else {
      setSelected(el?.id ?? null);
      if (!el) return;
      if (el.kind === "text") { p.onPause(); setDrag({ mode: "move", el, from: pt, dx: 0, dy: 0, scale: 1, moved: false }); }
      else if (pans(el)) setDrag({ mode: "pan", el, from: pt, base: m, moved: false });
      else if (composed) setDrag({ mode: "zmove", el, corner: [0, 0], from: pt, base: m, c: composed, others: othersOf(el.id), moved: false });
      else return;
    }
    // seuls les pointeurs capturés sont suivis (un doigt relâché ailleurs ne bloque pas le pincement suivant)
    pointers.current.set(e.pointerId, pt);
    (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
  }

  function onPointerMove(e: React.PointerEvent) {
    const pt = toOut(e);
    if (pointers.current.has(e.pointerId)) pointers.current.set(e.pointerId, pt);
    const d = drag;
    if (!d) {
      if (readOnly) return;
      const over = hit(elements, ...pt);
      setHover(over?.id ?? null);
      const h = handleAt(...pt);
      setCursor(h >= 0 ? (h === 0 || h === 3 ? "nwse-resize" : "nesw-resize")
        : over?.kind !== "overlay" && boundaryAt(pt[1]) ? "row-resize"
        : !over ? "default" : over.kind === "text" ? "move" : pans(over) ? "grab" : "move");
      return;
    }
    if (d.mode === "pinch") {
      if (pointers.current.size < 2) return;
      const [a, b] = [...pointers.current.values()];
      const s = Math.min(5, Math.max(0.2, Math.hypot(a[0] - b[0], a[1] - b[1]) / d.dist0));
      setDrag({ ...d, scale: s, moved: true });
      if (d.el.kind === "text") onLive({ name: assName(d.el.id), dx: 0, dy: 0, scale: s });
      else {
        const a2 = zoomAction(d.el, d.base, s);
        if (a2) edit("stage:pan", a2);
      }
      return;
    }
    const dx = pt[0] - d.from[0], dy = pt[1] - d.from[1];
    if (!d.moved && Math.hypot(dx, dy) < 3) return;
    if (d.mode === "move") {
      const r = moveRect(d.el.rect, dx, dy, isFullBand(d.el.id));
      setDrag({ ...d, dx: r.dx, dy: r.dy, moved: true });
      setGuides(r.snapped && !isFullBand(d.el.id) ? { x: CENTER, y: null } : null);
      onLive({ name: assName(d.el.id), dx: r.dx, dy: r.dy, scale: 1 });
      return;
    }
    if (d.mode === "resize") {
      const s = resizeScale(d.el.rect, d.from, pt);
      setDrag({ ...d, scale: s, moved: true });
      onLive({ name: assName(d.el.id), dx: 0, dy: 0, scale: s });
      return;
    }
    if (!d.moved) setDrag({ ...d, moved: true });
    if (d.mode === "zmove" || d.mode === "zresize") {
      const dst0 = dstOf(d.el.rect);
      const r = d.mode === "zmove" ? moveDst(dst0, dx, dy, d.others) : resizeDst(dst0, d.corner, pt, e.shiftKey, d.others);
      const a = dstAction(d.el, d.base, d.c, r.dst);
      if (a) edit("stage:zone", a);
      setGuides(r.guides.x !== null || r.guides.y !== null ? r.guides : null);
    } else if (d.mode === "zbound") {
      const a = boundaryAction(data, d.base, d.c, d.top, d.bottom, d.y0 + dy);
      if (a) edit("stage:zone", a);
    } else if (d.mode === "pan" && composed) {
      const a = panAction(d.base, zoneIndex(d.el.id), dx, dy);
      if (a) edit("stage:pan", a);
      setCursor("grabbing");
    } else if (d.mode === "boundary") {
      edit("stage:cam", camHeight(d.base, d.camH + dy));
    }
  }

  function onPointerUp(e: React.PointerEvent) {
    pointers.current.delete(e.pointerId);
    const d = drag;
    setDrag(null);
    setGuides(null);
    if (!d) return;
    if (d.mode === "pinch") {
      pointers.current.clear();
      if (d.el.kind === "text" && d.moved && d.scale !== 1 && boxes) {
        const a = textEdit(data, d.base, boxes, d.el.id, 0, 0, d.scale);
        if (a) dispatch(a); else onLive(null);
      } else endEdit();
      return;
    }
    if ((d.mode === "move" || d.mode === "resize") && d.moved && boxes) {
      const a = textEdit(data, m, boxes, d.el.id, d.dx, d.dy, d.mode === "resize" ? d.scale : 1);
      if (a) dispatch(a); else onLive(null);
    } else if (d.mode !== "move" && d.mode !== "resize") endEdit();
  }

  // molette sur une zone ou une incrustation : zoom (écouteur non passif, pour empêcher le défilement de la page)
  const wheelEnd = useRef<ReturnType<typeof setTimeout> | null>(null);
  const onWheel = useEffectEvent((e: WheelEvent) => {
    if (readOnly || !composed || !ref.current) return;
    const pt = toOut(e);
    const el = hit(elements, ...pt);
    if (!el || el.kind === "text") return;
    e.preventDefault();
    const a = zoomAction(el, m, e.deltaY < 0 ? ZOOM_STEP : 1 / ZOOM_STEP);
    if (!a) return;
    edit("stage:zoom", a);
    if (wheelEnd.current) clearTimeout(wheelEnd.current);
    wheelEnd.current = setTimeout(endEdit, 500);
  });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const h = (e: WheelEvent) => onWheel(e);
    el.addEventListener("wheel", h, { passive: false });
    return () => el.removeEventListener("wheel", h);
  }, []);

  function remove(id: ElementId) {
    const a = elementKind(id) === "zone" ? composed && zoneRemove(data, m, composed, zoneIndex(id)) : removeElement(id);
    if (a) dispatch(a);
    setSelected(null);
  }

  function onKeyDown(e: React.KeyboardEvent) {
    if (editingEl) return;
    if (!sel) {
      // au clavier : Entrée ou une flèche sélectionne le premier élément ; Tab passe ensuite d'un élément à l'autre
      const first = elements.find((el) => el.kind === "text") ?? elements[0];
      if (first && (e.key === "Enter" || e.key.startsWith("Arrow"))) { setSelected(first.id); e.preventDefault(); e.stopPropagation(); }
      return;
    }
    if (e.key === "Tab") {
      const i = elements.findIndex((el) => el.id === sel.id), next = elements[i + (e.shiftKey ? -1 : 1)];
      if (next) { setSelected(next.id); e.preventDefault(); e.stopPropagation(); }
      return;   // au bout de la liste : Tab quitte l'aperçu
    }
    const step = e.shiftKey ? 20 : 2;
    const arrows: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (e.key === "Escape") { setSelected(null); e.stopPropagation(); return; }
    if (readOnly) return;
    if (arrows[e.key]) {
      const [dx, dy] = arrows[e.key];
      if (sel.kind === "text") {
        if (!boxes) return;
        const r = moveRect(sel.rect, dx, dy, isFullBand(sel.id));
        const a = textEdit(data, m, boxes, sel.id, r.dx, r.dy);
        if (a) edit(`stage:nudge:${sel.id}`, a);
      } else if (composed) {
        const a = dstAction(sel, m, composed, moveDst(dstOf(sel.rect), dx, dy, null).dst);
        if (a) edit(`stage:nudge:${sel.id}`, a);
      }
    } else if (e.key === "Delete" || e.key === "Backspace") remove(sel.id);
    else if (e.key === "Enter" && sel.kind === "text") { p.onPause(); setEditing(sel.id); }
    else if (e.key === "Enter") p.onSource?.(sel.id);
    else return;
    e.preventDefault();
    e.stopPropagation();   // les raccourcis de l'éditeur (suppression dans la timeline…) ne voient pas la touche
  }

  function onDoubleClick(e: React.MouseEvent) {
    const pt = toOut(e);
    const el = hit(elements, ...pt);
    if (!el || readOnly) return;
    e.stopPropagation();
    if (el.kind === "text") { p.onPause(); setSelected(el.id); setEditing(el.id); }
    else { setSelected(el.id); p.onSource?.(el.id); }
  }

  // texte édité sur place
  const group = boxes ? subAt(boxes, outTime) : null;
  const phrase = group ? { kind: "subtitle" as const, words: group.words.filter((i): i is number => i !== null), start: 0, end: 0 } : null;
  const textOf = (id: ElementId) => id === "title" ? (m.title.text ?? data.clip.title)
    : id === "subs" ? (phrase ? phrase.words.map((i) => wordText(data, m, i)).filter(Boolean).join(" ") : "")
    : m.bands[bandIndex(id)]?.text ?? "";
  // `shown` : la phrase affichée à l'ouverture de l'édition (la lecture a pu avancer depuis)
  function commitText(id: ElementId, value: string, initial: string, shown: typeof phrase) {
    setEditing(null);
    ref.current?.focus({ preventScroll: true });
    const v = value.trim();
    if (v === initial.trim()) return;
    if (id === "title") dispatch({ type: "setTitle", patch: { text: v || null, ...(v ? {} : { enabled: false }) } });
    else if (id === "subs" && shown) dispatch({ type: "setWords", words: rewritePhrase(data, m, shown, v) });
    else if (bandIndex(id) >= 0) dispatch(v ? { type: "updateItem", key: "bands", index: bandIndex(id), patch: { text: v.slice(0, 200) } }
      : { type: "removeItem", key: "bands", index: bandIndex(id) });
  }

  const px = (r: Rect) => ({ left: r[0] * k, top: r[1] * k, width: (r[2] - r[0]) * k, height: (r[3] - r[1]) * k });
  // pendant le geste : contour déplacé ; après le lâcher, tant que le serveur n'a pas renvoyé l'ASS : décalage local
  const d = drag;
  const shownSel = !sel ? null
    : d && (d.mode === "move" || d.mode === "resize") && d.el.id === sel.id ? movedRect(sel.rect, d)
    : d && d.mode === "pinch" && d.el.id === sel.id && sel.kind === "text"
      ? movedRect(sel.rect, { mode: "move", el: sel, from: [0, 0], moved: true, dx: 0, dy: 0, scale: 1 }, d.scale)
    : p.live && p.live.name === assName(sel.id) ? movedRect(sel.rect, { mode: "move", el: sel, from: [0, 0], moved: true,
        dx: p.live.dx, dy: p.live.dy, scale: p.live.scale }, p.live.scale) : sel.rect;
  const bounds = camH !== null ? [camH] : pairs.map(([, , y]) => y);
  const announce = !sel ? "" : sel.kind === "zone" ? t("announce.zone", { role: t(`roles.${sel.role ?? "main"}`) })
    : sel.kind === "overlay" ? t(m.overlays?.[overlayIndex(sel.id)]?.asset ? "announce.image" : "announce.overlay") : t(`announce.${sel.id.replace(/\d+$/, "")}` as "announce.title");

  return (
    <div ref={ref} className="stage" tabIndex={readOnly ? -1 : 0} aria-label={t("label")} role="application"
         style={{ cursor }} onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp}
         onPointerCancel={onPointerUp} onPointerLeave={() => !drag && setHover(null)}
         onLostPointerCapture={(e) => pointers.current.delete(e.pointerId)}
         onDoubleClick={onDoubleClick} onKeyDown={onKeyDown}>
      {guides?.x != null && <div className="stage-guide" style={{ left: guides.x * k }} aria-hidden="true" />}
      {guides?.y != null && <div className="stage-guide-h" style={{ top: guides.y * k }} aria-hidden="true" />}
      {!readOnly && bounds.map((y) => (
        <div key={y} className="stage-boundary" style={{ top: y * k }} aria-hidden="true"
             data-active={drag?.mode === "boundary" || (drag?.mode === "zbound" && drag.y0 === y) || undefined} />
      ))}
      {/* sous-titres absents à cet instant : leur place, en pointillé, pour les attraper quand même */}
      {(() => { const g = byId("subs"); return g?.ghost && !readOnly && (
        <div className="stage-ghost" style={px(widen(selected === "subs" && shownSel ? shownSel : g.rect, 320))} aria-hidden="true">{t("subsGhost")}</div>
      ); })()}
      {hover && hover !== selected && byId(hover) && byId(hover)!.kind !== "zone" && (
        <div className="stage-hover" style={px(byId(hover)!.rect)} aria-hidden="true" />
      )}
      {sel && shownSel && (
        <div className="stage-sel" data-kind={sel.kind} style={px(shownSel)} aria-hidden="true">
          {!readOnly && HANDLES.map(([hx, hy]) => (
            <span key={`${hx}${hy}`} className="stage-handle" style={{ left: `${hx * 100}%`, top: `${hy * 100}%` }} />
          ))}
        </div>
      )}
      {editing && editingEl && (
        <InlineText key={editing} rect={px(editingEl.rect)} initial={textOf(editing)} phrase={phrase} multiline={editing !== "subs"}
                    label={t("editText")}
                    onDone={(v, initial, shown) => {
                      if (v === null) { setEditing(null); ref.current?.focus({ preventScroll: true }); }
                      else commitText(editing, v, initial, shown);
                    }} />
      )}
      <p className="sr-only" aria-live="polite">{announce}</p>
    </div>
  );
}

/** Contour élargi à `min` px de sortie au moins, autour du même centre. */
function widen(r: Rect, min: number): Rect {
  const w = r[2] - r[0];
  if (w >= min) return r;
  const cx = (r[0] + r[2]) / 2;
  return [cx - min / 2, r[1], cx + min / 2, r[3]];
}

function movedRect(r: Rect, d: Drag, liveScale = 1): Rect {
  if (d.mode !== "move" && d.mode !== "resize") return r;
  const s = d.mode === "resize" ? d.scale : liveScale;
  const cx = (r[0] + r[2]) / 2 + (d.mode === "move" ? d.dx : 0), cy = (r[1] + r[3]) / 2 + (d.mode === "move" ? d.dy : 0);
  const hw = (r[2] - r[0]) * s / 2, hh = (r[3] - r[1]) * s / 2;
  return [cx - hw, cy - hh, cx + hw, cy + hh];
}

function Btn({ label, onClick, children, active, disabled }: { label: string; onClick: () => void; children: ReactNode;
  active?: boolean; disabled?: boolean }) {
  return <button type="button" className="stage-btn" title={label} aria-label={label} aria-pressed={active} disabled={disabled}
                 onClick={onClick}>{children}</button>;
}

function FontPick({ fonts, font, bold, label, onPick }: { fonts: FontInfo[]; font: string; bold: boolean; label: string;
  onPick: (f: FontInfo) => void }) {
  let cur = fonts.findIndex((f) => f.ass === font && f.bold === bold);
  if (cur < 0) cur = fonts.findIndex((f) => f.ass === font);
  return (
    <select className="stage-select" aria-label={label} title={label} value={cur < 0 ? "" : String(cur)}
            onChange={(e) => { const f = fonts[Number(e.target.value)]; if (f) onPick(f); }}>
      {cur < 0 && <option value="">{font}</option>}
      {fonts.map((f, i) => <option key={i} value={i}>{f.label}</option>)}
    </select>
  );
}

function ColorPick({ value, label, onPick }: { value: string; label: string; onPick: (v: string) => void }) {
  return (
    <label className="stage-color" title={label}>
      <span className="sr-only">{label}</span>
      <input type="color" value={value} onChange={(e) => onPick(e.target.value.toUpperCase())} />
    </label>
  );
}

interface ToolsProps {
  data: EditorData; montage: Montage; boxes: Boxes | null; dispatch: Dispatch<HistoryAction>;
  id: ElementId; onEdit: () => void; onDone: () => void; onReframe: () => void; onCam: () => void; layoutMenu?: ReactNode;
  /** Instant source et hauteur du bandeau titre : zones de l'image affichée. */
  time?: number; band?: number;
  onSource?: (id: ElementId) => void;
  /** Menu « Changer l'image » d'une incrustation d'image. */
  imageMenu?: ReactNode;
}

/** Barre contextuelle de l'élément sélectionné sur l'aperçu (posée au-dessus de l'aperçu, sur une ligne). */
export function StageTools(p: ToolsProps) {
  const t = useTranslations("editor.stage");
  const { dispatch, id } = p;
  const kind = elementKind(id);
  const onRemove = () => { const a = removeElement(id); if (a) dispatch(a); p.onDone(); };
  return (
    <div className="stage-toolbar" role="toolbar" aria-label={t(`toolbar.${kind === "text" ? id.replace(/\d+$/, "") : kind}` as "toolbar.title")}>
      {kind === "text" ? <ToolButtons {...p} onRemove={onRemove} /> : <ZoneButtons {...p} />}
      <Btn label={t("deselect")} onClick={p.onDone}><X /></Btn>
    </div>
  );
}

/** Outils d'une zone de la mise en page ou d'une incrustation. */
function ZoneButtons(p: ToolsProps) {
  const t = useTranslations("editor.stage");
  const { data, montage: m, dispatch, id } = p;
  const c = useMemo(() => composeAt(data, m, p.time ?? m.trim.start, p.band ?? 0), [data, m, p.time, p.band]);
  const run = (a: Action | null | undefined, done = false) => { if (a) dispatch(a); if (done) p.onDone(); };
  const recrop = <Btn label={t("recrop")} onClick={() => p.onSource?.(id)}><Crop /></Btn>;
  if (id.startsWith("overlay")) {
    const i = overlayIndex(id), n = m.overlays?.length ?? 0, o = m.overlays?.[i];
    const fade = o?.fade ?? 0;
    return (<>
      {recrop}
      {o?.asset && p.imageMenu}
      <Btn label={t("fade")} active={fade > 0} onClick={() => run(overlayFade(i, fade > 0 ? 0 : 0.5))}><Blend /></Btn>
      <Btn label={t("front")} disabled={i >= n - 1} onClick={() => run(overlayOrder(m, i, 1))}><BringToFront /></Btn>
      <Btn label={t("back")} disabled={i <= 0} onClick={() => run(overlayOrder(m, i, -1))}><SendToBack /></Btn>
      <Btn label={t("deleteOverlay")} onClick={() => run(removeElement(id), true)}><Trash2 /></Btn>
    </>);
  }
  const i = zoneIndex(id), zone = c?.scene.placements[i];
  if (!c || !zone) return null;
  const n = c.scene.placements.length;
  const auto = !c.zoned || c.f.zones?.[i]?.src == null;
  const black = c.zoned && c.f.bg === "black";
  return (<>
    {!c.zoned && p.layoutMenu}
    {recrop}
    {zone.role === "cam" && c.mode === "camsplit" && <Btn label={t("changeCam")} onClick={p.onCam}><Webcam /></Btn>}
    <Btn label={t("autoSource")} active={auto} disabled={auto} onClick={() => run(zoneSource(data, m, c, i, null))}><LocateFixed /></Btn>
    <Btn label={t("front")} disabled={i >= n - 1} onClick={() => run(zoneOrder(data, m, c, i, 1))}><BringToFront /></Btn>
    <Btn label={t("back")} disabled={i <= 0} onClick={() => run(zoneOrder(data, m, c, i, -1))}><SendToBack /></Btn>
    <Btn label={t("bgBlur")} active={!black} onClick={() => run(zoneBackground(data, m, c, "blur"))}><Droplet /></Btn>
    <Btn label={t("bgBlack")} active={black} onClick={() => run(zoneBackground(data, m, c, "black"))}><Square /></Btn>
    {c.zoned && <Btn label={t("resetLayout")} onClick={() => run(zoneReset(data, m, c))}><LayoutTemplate /></Btn>}
    <Btn label={t("deleteZone")} onClick={() => run(zoneRemove(data, m, c, i), true)}><Trash2 /></Btn>
    <span className="stage-hint">{t("zoneHint")}</span>
  </>);
}

function ToolButtons(p: ToolsProps & { onRemove: () => void }) {
  const t = useTranslations("editor.stage");
  const { data, montage: m, dispatch, boxes, id } = p;
  const size = (f: number) => { const a = bumpSize(data, m, id, f); if (a) dispatch(a); };
  const center = () => { const a = centerAction(m, id); if (a) dispatch(a); };
  const common = (<>
    <Btn label={t("editText")} onClick={p.onEdit}><Pencil /></Btn>
    <Btn label={t("smaller")} onClick={() => size(1 / 1.1)}><Minus /></Btn>
    <Btn label={t("bigger")} onClick={() => size(1.1)}><Plus /></Btn>
    <Btn label={t("center")} onClick={center}><AlignCenterHorizontal /></Btn>
  </>);
  if (id === "title") {
    const tb = titleBar(data, m);
    const banded = (boxes?.title?.band ?? 0) > 0 || tb.avoid_faces === false;
    const set = (field: string, value: unknown) => dispatch(titleField(m, field, value));
    return (<>
      {common}
      <FontPick fonts={data.fonts} font={String(tb.font ?? "Montserrat ExtraBold")} bold={false} label={t("font")}
                onPick={(f) => set("font", f.ass)} />
      <ColorPick value={String(tb.text_color ?? DEFAULT_COLORS.titleText)} label={t("textColor")} onPick={(v) => set("text_color", v)} />
      <ColorPick value={String(tb.box_color ?? DEFAULT_COLORS.titleBox)} label={t("boxColor")} onPick={(v) => set("box_color", v)} />
      {banded && (
        <Btn label={tb.avoid_faces === false ? t("bandOn") : t("bandOff")} active={tb.avoid_faces !== false}
             onClick={() => set("avoid_faces", tb.avoid_faces === false)}><PanelTop /></Btn>
      )}
      <Btn label={t("hideTitle")} onClick={p.onRemove}><EyeOff /></Btn>
    </>);
  }
  if (id === "subs") {
    const val = (f: string) => styleValue(data, m, f);
    const highlight = val("highlight") as string | null | undefined;
    return (<>
      {common}
      <FontPick fonts={data.fonts} font={String(val("font") ?? "Montserrat Black")} bold={!!val("bold")} label={t("font")}
                onPick={(f) => dispatch({ type: "batch", actions: [{ type: "setStyle", field: "font", value: f.ass },
                  { type: "setStyle", field: "bold", value: f.bold }] })} />
      <ColorPick value={String(val("color") ?? DEFAULT_COLORS.subtitles)} label={t("textColor")}
                 onPick={(v) => dispatch({ type: "setStyle", field: "color", value: v })} />
      <Btn label={highlight === null ? t("highlightOn") : t("highlightOff")} active={highlight !== null}
           onClick={() => dispatch({ type: "setStyle", field: "highlight", value: highlight === null ? DEFAULT_HIGHLIGHT : null })}>
        <Eye />
      </Btn>
      {highlight !== null && (
        <ColorPick value={String(highlight ?? DEFAULT_HIGHLIGHT)} label={t("highlightColor")}
                   onPick={(v) => dispatch({ type: "setStyle", field: "highlight", value: v })} />
      )}
      <Btn label={t("hideSubs")} onClick={p.onRemove}><EyeOff /></Btn>
    </>);
  }
  const i = bandIndex(id), b = m.bands[i];
  if (!b) return null;
  const patch = (patch: Partial<typeof b>) => dispatch({ type: "updateItem", key: "bands", index: i, patch });
  return (<>
    {common}
    <FontPick fonts={data.fonts} font={b.font} bold={b.bold} label={t("font")} onPick={(f) => patch({ font: f.ass, bold: f.bold })} />
    <ColorPick value={b.color} label={t("textColor")} onPick={(v) => patch({ color: v })} />
    <ColorPick value={b.background} label={t("background")} onPick={(v) => patch({ background: v })} />
    <Btn label={t("fullWidth")} active={b.full_width} onClick={() => patch({ full_width: !b.full_width })}><PanelTop /></Btn>
    <Btn label={t("deleteBand")} onClick={p.onRemove}><Trash2 /></Btn>
  </>);
}

function InlineText<P>({ rect, initial, phrase, multiline, label, onDone }: {
  rect: { left: number; top: number; width: number; height: number }; initial: string; phrase: P; multiline: boolean;
  label: string; onDone: (value: string | null, initial: string, phrase: P) => void }) {
  const [value, setValue] = useState(initial);
  const [opened] = useState(() => ({ initial, phrase }));   // figés à l'ouverture
  const area = useRef<HTMLTextAreaElement>(null);
  const done = useRef(false);   // Échap ou Entrée font perdre le focus : le blur qui suit ne valide pas une 2e fois
  const finish = (v: string | null) => { if (!done.current) { done.current = true; onDone(v, opened.initial, opened.phrase); } };
  useEffect(() => { area.current?.focus(); area.current?.select(); }, []);
  const width = Math.max(rect.width, 180);
  return (
    <textarea ref={area} className="stage-input" aria-label={label} value={value} rows={multiline ? 2 : 1}
              style={{ left: rect.left + rect.width / 2 - width / 2, top: rect.top, width, minHeight: rect.height }}
              onChange={(e) => setValue(e.target.value)} onPointerDown={(e) => e.stopPropagation()}
              onBlur={() => finish(value)}
              onKeyDown={(e) => {
                e.stopPropagation();
                if (e.key === "Escape") { e.preventDefault(); finish(null); }
                else if (e.key === "Enter" && !(multiline && e.shiftKey)) { e.preventDefault(); finish(value); }
              }} />
  );
}
