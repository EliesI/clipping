"use client";
// Calque d'édition posé sur l'aperçu : cliquer un élément le sélectionne (cadre, poignées, barre flottante), on le
// glisse, le redimensionne, on édite son texte sur place. Les textes bougent tout de suite (ASS décalé localement,
// `onLive`) ; le montage n'est modifié qu'au lâcher, en une seule annulation.
import { useEffect, useEffectEvent, useMemo, useRef, useState, type Dispatch, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { AlignCenterHorizontal, Crop, Eye, EyeOff, Minus, PanelTop, Pencil, Plus, Trash2, Webcam, X } from "lucide-react";
import { composeAt, OUT_H, OUT_W } from "@/lib/compose";
import type { Action, HistoryAction } from "@/lib/montage";
import { DEFAULT_COLORS, DEFAULT_HIGHLIGHT, styleValue, titleBar } from "@/lib/panels";
import { rewritePhrase, wordText } from "@/lib/phrases";
import { segmentAt } from "@/lib/reframe";
import { assName, bandIndex, bumpSize, camHeight, centerAction, elementKind, elementsAt, hit, imageEdit, moveRect,
  removeElement, resizeScale, subAt, textEdit, titleField, type Boxes, type ElementId, type Rect, type StageElement } from "@/lib/stage";
import type { EditorData, FontInfo, Montage } from "@/lib/types";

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
  /** Menu de mise en page de l'image (barre contextuelle de l'image). */
  layoutMenu?: ReactNode;
  /** Élément sélectionné et élément dont le texte est édité sur place (tenus par l'éditeur : la barre contextuelle,
   *  au-dessus de l'aperçu, agit sur la même sélection). */
  selected: ElementId | null; onSelect: (id: ElementId | null) => void;
  editing: ElementId | null; onEditing: (id: ElementId | null) => void;
}

type Drag =
  | { mode: "move" | "resize"; el: StageElement; from: [number, number]; dx: number; dy: number; scale: number; moved: boolean }
  | { mode: "pan"; el: StageElement; from: [number, number]; base: Montage; moved: boolean }
  | { mode: "boundary"; from: [number, number]; camH: number; base: Montage; moved: boolean }
  // deux doigts : zoom de l'image, ou taille d'un texte
  | { mode: "pinch"; el: StageElement; from: [number, number]; base: Montage; dist0: number; scale: number; moved: boolean };

const HANDLES = [[0, 0], [1, 0], [0, 1], [1, 1]] as const;
const BOUNDARY_PX = 14;   // tolérance (px de sortie) pour attraper la limite webcam / jeu
const ZOOM_STEP = 1.1;

export default function StageOverlay(p: Props) {
  const { data, montage: m, boxes, band, time, outTime, readOnly, dispatch, edit, endEdit, onLive } = p;
  const t = useTranslations("editor.stage");
  const ref = useRef<HTMLDivElement>(null);
  const { selected, editing } = p;
  const setSelected = p.onSelect, setEditing = p.onEditing;
  const [hover, setHover] = useState<ElementId | null>(null);
  const [cursor, setCursor] = useState("default");
  const [guide, setGuide] = useState(false);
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
  const toOut = (e: { clientX: number; clientY: number }): [number, number] => {
    const r = ref.current!.getBoundingClientRect();
    return [(e.clientX - r.left) * OUT_W / r.width, (e.clientY - r.top) * OUT_H / r.height];
  };
  const camH = composed?.mode === "camsplit" ? composed.cam!.camH : null;
  const nearBoundary = (y: number) => camH !== null && Math.abs(y - camH) <= BOUNDARY_PX;
  const handleAt = (x: number, y: number) => {
    if (!sel || sel.kind !== "text") return false;
    const r = 18 / k;   // poignée de 18 px écran, en px de sortie
    return HANDLES.some(([hx, hy]) => Math.abs(x - sel.rect[hx * 2]) <= r && Math.abs(y - sel.rect[1 + hy * 2]) <= r);
  };
  const isFullBand = (id: ElementId) => bandIndex(id) >= 0 && !!m.bands[bandIndex(id)]?.full_width;

  function onPointerDown(e: React.PointerEvent) {
    if (editing && !editingEl) setEditing(null);   // élément édité disparu (fin de son temps) : édition abandonnée
    if (readOnly || e.button !== 0 || editingEl) return;
    const pt = toOut(e);
    ref.current?.focus({ preventScroll: true });
    if (pointers.current.size === 1 && drag && (drag.mode === "pan" || drag.mode === "move")) {
      pointers.current.set(e.pointerId, pt);
      const [a, b] = [...pointers.current.values()];
      onLive(null);
      setDrag({ mode: "pinch", el: drag.el, from: pt, base: drag.mode === "pan" ? drag.base : m,
                dist0: Math.max(10, Math.hypot(a[0] - b[0], a[1] - b[1])), scale: 1, moved: false });
      (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
      return;
    }
    if (handleAt(...pt)) {
      p.onPause();
      setDrag({ mode: "resize", el: sel!, from: pt, dx: 0, dy: 0, scale: 1, moved: false });
    } else if (nearBoundary(pt[1])) {
      setDrag({ mode: "boundary", from: pt, camH: camH!, base: m, moved: false });
    } else {
      const el = hit(elements, ...pt);
      setSelected(el?.id ?? null);
      if (!el) return;
      if (el.kind === "text") { p.onPause(); setDrag({ mode: "move", el, from: pt, dx: 0, dy: 0, scale: 1, moved: false }); }
      else if (el.kind === "image") setDrag({ mode: "pan", el, from: pt, base: m, moved: false });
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
      setCursor(handleAt(...pt) ? "nwse-resize" : nearBoundary(pt[1]) ? "row-resize"
        : over?.kind === "text" ? "move" : over?.kind === "image" ? "grab" : "default");
      return;
    }
    if (d.mode === "pinch") {
      if (pointers.current.size < 2) return;
      const [a, b] = [...pointers.current.values()];
      const s = Math.min(5, Math.max(0.2, Math.hypot(a[0] - b[0], a[1] - b[1]) / d.dist0));
      setDrag({ ...d, scale: s, moved: true });
      if (d.el.kind === "text") onLive({ name: assName(d.el.id), dx: 0, dy: 0, scale: s });
      else if (d.el.kind === "image") {
        const target = segmentAt(data, d.base, time);
        const framing = target && imageEdit(data, d.base, composeAt(data, d.base, time, band)!, target,
          Number(d.el.id.slice(5)), 0, 0, s);
        if (framing) edit("stage:pan", { type: "setFraming", framing });
      }
      return;
    }
    const dx = pt[0] - d.from[0], dy = pt[1] - d.from[1];
    if (!d.moved && Math.hypot(dx, dy) < 3) return;
    if (d.mode === "move") {
      const r = moveRect(d.el.rect, dx, dy, isFullBand(d.el.id));
      setDrag({ ...d, dx: r.dx, dy: r.dy, moved: true });
      setGuide(r.snapped && !isFullBand(d.el.id));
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
    if (d.mode === "pan" && composed) {
      const target = segmentAt(data, d.base, time);
      const framing = target && imageEdit(data, d.base, composeAt(data, d.base, time, band)!, target,
        Number(d.el.id.slice(5)), dx, dy);
      if (framing) edit("stage:pan", { type: "setFraming", framing });
      setCursor("grabbing");
    } else if (d.mode === "boundary") {
      edit("stage:cam", camHeight(d.base, d.camH + dy));
    }
  }

  function onPointerUp(e: React.PointerEvent) {
    pointers.current.delete(e.pointerId);
    const d = drag;
    setDrag(null);
    setGuide(false);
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
    } else if (d.mode === "pan" || d.mode === "boundary") endEdit();
  }

  // molette sur l'image : zoom (écouteur non passif, pour empêcher le défilement de la page)
  const wheelEnd = useRef<ReturnType<typeof setTimeout> | null>(null);
  const onWheel = useEffectEvent((e: WheelEvent) => {
    if (readOnly || !composed || !ref.current) return;
    const pt = toOut(e);
    const el = hit(elements, ...pt);
    if (el?.kind !== "image") return;
    e.preventDefault();
    const target = segmentAt(data, m, time);
    const framing = target && imageEdit(data, m, composed, target, Number(el.id.slice(5)), 0, 0,
      e.deltaY < 0 ? ZOOM_STEP : 1 / ZOOM_STEP);
    if (!framing) return;
    edit("stage:zoom", { type: "setFraming", framing });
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
    const a = removeElement(id);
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
    if (sel.kind !== "text" || readOnly) return;
    if (arrows[e.key] && boxes) {
      const [dx, dy] = arrows[e.key];
      const r = moveRect(sel.rect, dx, dy, isFullBand(sel.id));
      const a = textEdit(data, m, boxes, sel.id, r.dx, r.dy);
      if (a) edit(`stage:nudge:${sel.id}`, a);
    } else if (e.key === "Delete" || e.key === "Backspace") remove(sel.id);
    else if (e.key === "Enter") { p.onPause(); setEditing(sel.id); }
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
    else if (el.kind === "image") p.onReframe();
    else p.onCam();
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

  return (
    <div ref={ref} className="stage" tabIndex={readOnly ? -1 : 0} aria-label={t("label")} role="application"
         style={{ cursor }} onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp}
         onPointerCancel={onPointerUp} onPointerLeave={() => !drag && setHover(null)}
         onLostPointerCapture={(e) => pointers.current.delete(e.pointerId)}
         onDoubleClick={onDoubleClick} onKeyDown={onKeyDown}>
      {guide && <div className="stage-guide" style={{ left: (OUT_W / 2) * k }} aria-hidden="true" />}
      {camH !== null && !readOnly && (
        <div className="stage-boundary" style={{ top: camH * k }} aria-hidden="true" data-active={drag?.mode === "boundary" || undefined} />
      )}
      {/* sous-titres absents à cet instant : leur place, en pointillé, pour les attraper quand même */}
      {(() => { const g = byId("subs"); return g?.ghost && !readOnly && (
        <div className="stage-ghost" style={px(widen(selected === "subs" && shownSel ? shownSel : g.rect, 320))} aria-hidden="true">{t("subsGhost")}</div>
      ); })()}
      {hover && hover !== selected && byId(hover)?.kind === "text" && (
        <div className="stage-hover" style={px(byId(hover)!.rect)} aria-hidden="true" />
      )}
      {sel && shownSel && (
        <div className="stage-sel" data-kind={sel.kind} style={px(shownSel)} aria-hidden="true">
          {sel.kind === "text" && !readOnly && HANDLES.map(([hx, hy]) => (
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
      <p className="sr-only" aria-live="polite">{sel ? t(`announce.${sel.kind === "text" ? sel.id.replace(/\d+$/, "") : sel.kind}` as "announce.title") : ""}</p>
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

function Btn({ label, onClick, children, active }: { label: string; onClick: () => void; children: ReactNode; active?: boolean }) {
  return <button type="button" className="stage-btn" title={label} aria-label={label} aria-pressed={active} onClick={onClick}>{children}</button>;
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
}

/** Barre contextuelle de l'élément sélectionné sur l'aperçu (posée au-dessus de l'aperçu, sur une ligne). */
export function StageTools(p: ToolsProps) {
  const t = useTranslations("editor.stage");
  const { dispatch, id } = p;
  const kind = elementKind(id);
  const onRemove = () => { const a = removeElement(id); if (a) dispatch(a); p.onDone(); };
  return (
    <div className="stage-toolbar" role="toolbar" aria-label={t(`toolbar.${kind === "text" ? id.replace(/\d+$/, "") : kind}` as "toolbar.title")}>
      <ToolButtons {...p} kind={kind} onRemove={onRemove} />
      <Btn label={t("deselect")} onClick={p.onDone}><X /></Btn>
    </div>
  );
}

function ToolButtons(p: ToolsProps & { kind: StageElement["kind"]; onRemove: () => void }) {
  const t = useTranslations("editor.stage");
  const { data, montage: m, dispatch, boxes, id } = p;
  if (p.kind === "image") return (<>
    {p.layoutMenu}
    <Btn label={t("reframe")} onClick={p.onReframe}><Crop /></Btn>
    <span className="stage-hint">{t("panHint")}</span>
  </>);
  if (p.kind === "cam") return (<>
    <Btn label={t("changeCam")} onClick={p.onCam}><Webcam /></Btn>
    <span className="stage-hint">{t("camHint")}</span>
  </>);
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
