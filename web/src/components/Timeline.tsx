"use client";
// Timeline à pistes : règle en secondes du clip, bornes, cadrage, sous-titres, bandes, B-roll et musique.
// Cliquer sur la règle déplace la tête de lecture ; glisser un bloc (ou ses poignées) le déplace ou le redimensionne.
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import type { Dispatch, PointerEvent as ReactPointerEvent } from "react";
import type { HistoryAction } from "@/lib/montage";
import { TRACKS, buildItems, dragAction, dragLimits, dragResult, toPx, toTime, viewRange } from "@/lib/timeline";
import type { DragLimits, Track, TrackItem } from "@/lib/timeline";
import type { EditorData, Montage } from "@/lib/types";

export type Selection = { track: Track; id: string } | null;

interface Props { data: EditorData; montage: Montage; time: number; onSeek: (t: number) => void;
  dispatch: Dispatch<HistoryAction>; selected: Selection; onSelect: (s: Selection) => void;
  /** Signale le début et la fin d'un glisser d'élément (l'éditeur ignore alors annuler / rétablir). */
  onDragChange?: (dragging: boolean) => void; }

const RULER_H = 26, TRACK_H = 36;
const HINT: Record<Track, string> = {
  clip: "Bornes du clip : glisser pour déplacer, tirer un bord pour couper",
  framing: "Cadrage : plans automatiques et segments retouchés",
  words: "Sous-titres : un bloc par mot",
  bands: "Bandes de texte", broll: "Plans de coupe (B-roll)", music: "Musique",
};

type Mode = "move" | "start" | "end";
// `last` : bornes envoyées en dernier (au départ celles de l'élément) ; `pushed` : une entrée d'historique existe déjà
type Drag = { kind: "scrub" } | { kind: "item"; item: TrackItem; mode: Mode | null; x0: number; limits: DragLimits;
  last: TrackItem; pushed: boolean };

export default function Timeline({ data, montage, time, onSeek, dispatch, selected, onSelect, onDragChange }: Props) {
  const [pxPerSec, setPxPerSec] = useState(60);
  const scrollRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const view = viewRange(data, montage);
  const items = useMemo(() => buildItems(data, montage), [data, montage]);
  const width = (view[1] - view[0]) * pxPerSec;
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

  const timeAt = (clientX: number) => {
    const rect = contentRef.current!.getBoundingClientRect();
    return Math.min(view[1], Math.max(view[0], toTime(clientX - rect.left, view, pxPerSec)));
  };

  const onPointerDown = (ev: ReactPointerEvent<HTMLDivElement>) => {
    if (ev.button !== 0) return;
    const target = ev.target as HTMLElement;
    if (target.closest(".ruler")) {
      drag.current = { kind: "scrub" };
      ev.currentTarget.setPointerCapture(ev.pointerId);
      onSeek(timeAt(ev.clientX));
      return;
    }
    const el = target.closest<HTMLElement>(".item");
    if (!el) return;
    const item = items.find((i) => i.track === el.dataset.track && i.id === el.dataset.id);
    if (!item) return;
    onSelect({ track: item.track, id: item.id });
    const fixed = item.track === "framing" && item.kind === "auto";
    const mode: Mode = target.classList.contains("h-start") ? "start" : target.classList.contains("h-end") ? "end" : "move";
    drag.current = { kind: "item", item, mode: fixed ? null : mode, x0: ev.clientX,
      limits: dragLimits(item, data, montage), last: item, pushed: false };
    if (!fixed) onDragChange?.(true);
    ev.currentTarget.setPointerCapture(ev.pointerId);
    if (item.track !== "clip") onSeek(Math.max(item.start, montage.trim.start));
  };

  const onPointerMove = (ev: ReactPointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d) return;
    if (d.kind === "scrub") { onSeek(timeAt(ev.clientX)); return; }
    if (!d.mode) return;
    const { start, end } = dragResult(d.item, d.mode, (ev.clientX - d.x0) / pxPerSec, d.limits.range, d.limits.len);
    // comparé aux dernières bornes envoyées : rien si elles n'ont pas bougé
    const action = dragAction(d.last, montage, start, end);
    if (!action) return;
    // le premier mouvement crée l'entrée d'historique, les suivants la remplacent : un glisser = une annulation
    dispatch({ ...action, merge: d.pushed });
    d.last = { ...d.last, start, end };
    d.pushed = true;
  };

  const onPointerUp = () => {
    if (drag.current?.kind === "item" && drag.current.mode) onDragChange?.(false);
    drag.current = null;
  };

  const step = pxPerSec >= 120 ? 1 : pxPerSec >= 50 ? 2 : 5;
  const ticks: number[] = [];
  for (let c = Math.ceil((view[0] - montage.trim.start) / step) * step; montage.trim.start + c < view[1]; c += step) ticks.push(c);

  return (
    <section className="timeline">
      <div className="tl-toolbar">
        <label title="Zoom de la timeline (pixels par seconde)">
          Zoom <input type="range" min={20} max={400} value={pxPerSec} onChange={(e) => setPxPerSec(Number(e.target.value))} />
        </label>
      </div>
      <div className="tl-body">
        <div className="tl-labels">
          <div />
          {TRACKS.map(([track, label]) => <div key={track} title={HINT[track]}>{label}</div>)}
        </div>
        <div className="tl-scroll" ref={scrollRef}>
          <div className="tl-content" ref={contentRef} style={{ width, height: RULER_H + TRACKS.length * TRACK_H }}
               onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={onPointerUp}>
            <div className="ruler" style={{ width }} title="Cliquer ou glisser pour déplacer la tête de lecture">
              {ticks.map((c) => <div key={c} className="tick" style={{ left: x(montage.trim.start + c) }}>{c} s</div>)}
            </div>
            {TRACKS.map(([track], r) => (
              <div key={track} className="track" data-track={track} style={{ top: RULER_H + r * TRACK_H, width }}>
                {items.filter((it) => it.track === track).map((it) => {
                  const cls = ["item", it.track, it.kind === "hidden" && "hidden", it.kind === "auto" && "auto",
                    it.edited && "edited", selected?.track === it.track && selected.id === it.id && "selected"];
                  return (
                    <div key={it.id} className={cls.filter(Boolean).join(" ")} data-track={it.track} data-id={it.id}
                         style={{ left: x(it.start), width: Math.max(4, (it.end - it.start) * pxPerSec) }}
                         title={it.kind === "auto" ? `${it.label} (plan automatique)` : it.label}>
                      {it.resizable && <span className="h h-start" title="Tirer pour changer le début" />}
                      {it.label}
                      {it.resizable && <span className="h h-end" title="Tirer pour changer la fin" />}
                    </div>
                  );
                })}
              </div>
            ))}
            <div className="outside" style={{ left: 0, width: x(montage.trim.start) }} />
            <div className="outside" style={{ left: x(montage.trim.end), width: Math.max(0, width - x(montage.trim.end)) }} />
            <div className="playhead" style={{ left: head }} />
          </div>
        </div>
      </div>
    </section>
  );
}
