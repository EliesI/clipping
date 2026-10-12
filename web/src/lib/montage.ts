import type { Band, Broll, Cut, EditorData, FramingSegment, Montage, Music, Overlay, Plan, WordEdit } from "./types";

/** Montage enregistré, sinon bornes et modèle du clip, le reste vide. */
export function initialMontage(data: EditorData): Montage {
  // montage enregistré avant les passages coupés : sans `cuts`
  return data.montage ? { ...data.montage, cuts: data.montage.cuts ?? [], overlays: data.montage.overlays ?? [] } : {
    trim: { start: data.clip.start, end: data.clip.end }, framing: [], words: {},
    style: { template: data.clip.template, overrides: {} }, title: {}, hook_keyword: null,
    bands: [], broll: [], music: [], overlays: [], voice_volume: 1, cuts: [],
  };
}

export type ListKey = "bands" | "broll" | "music" | "cuts" | "overlays";
type Item = { bands: Band; broll: Broll; music: Music; cuts: Cut; overlays: Overlay };
/** Liste du montage (les incrustations manquent dans un montage enregistré avant elles). */
const list = <K extends ListKey>(m: Montage, key: K) => (m[key] ?? []) as Item[K][];

export type Action =
  | { type: "setTrim"; start: number; end: number }
  | { type: "upsertSegment"; index: number | null; seg: FramingSegment }
  | { type: "removeSegment"; index: number }
  | { type: "split"; at: number; plan: Plan }
  | { type: "setWord"; index: number; edit: WordEdit | null }
  | { type: "setStyle"; field: string; value: unknown }
  | { type: "resetStyle"; field: string }
  | { type: "setTemplate"; name: string; dropFraming?: boolean }
  | { type: "setCamBox"; box: number[] | null }
  | { type: "setTitle"; patch: Montage["title"] }
  | { type: "setKeyword"; word: string | null }
  | { type: "addItem"; key: ListKey; item: Item[ListKey] }
  | { type: "updateItem"; key: ListKey; index: number; patch: Partial<Item[ListKey]> }
  | { type: "removeItem"; key: ListKey; index: number }
  | { type: "setVoiceVolume"; value: number }
  // fusion et suppression de plusieurs éléments en une seule annulation (timeline)
  | { type: "setFraming"; framing: Montage["framing"] }
  | { type: "setWords"; words: Montage["words"] }
  | { type: "setList"; key: ListKey; items: Item[ListKey][] }
  | { type: "batch"; actions: Action[] }   // plusieurs retouches en une seule annulation
  | { type: "setSplits"; splits: number[] }   // points de coupe du clip (touche C)
  | { type: "setMarkers"; markers: number[] };

const sorted = (segs: FramingSegment[]) => [...segs].sort((a, b) => a.start - b.start);

function shotBounds(plan: Plan, t: number): [number, number] {
  const i = Math.round((t - plan.start) * plan.fps);
  const sh = plan.shots.find((s) => i >= s.a && i < s.b) ?? plan.shots[plan.shots.length - 1];
  return [plan.start + sh.a / plan.fps, plan.start + sh.b / plan.fps];
}

export function reduce(m: Montage, a: Action): Montage {
  switch (a.type) {
    case "setTrim": return { ...m, trim: { start: a.start, end: a.end } };
    case "upsertSegment": {
      const framing = [...m.framing];
      if (a.index === null) framing.push(a.seg); else framing[a.index] = a.seg;
      return { ...m, framing: sorted(framing) };
    }
    case "removeSegment": return { ...m, framing: m.framing.filter((_, i) => i !== a.index) };
    case "split": {
      const idx = m.framing.findIndex((s) => s.start < a.at && a.at < s.end);
      if (idx >= 0) {   // coupe un segment existant : les deux moitiés gardent ses réglages
        const s = m.framing[idx];
        const framing = [...m.framing];
        framing.splice(idx, 1, { ...s, end: a.at }, { ...s, start: a.at });
        return { ...m, framing: sorted(framing) };
      }
      const [lo, hi] = shotBounds(a.plan, a.at);   // sinon : le plan automatique sous la tête de lecture
      if (a.at <= lo || a.at >= hi) return m;
      return { ...m, framing: sorted([...m.framing, { start: lo, end: a.at }, { start: a.at, end: hi }]) };
    }
    case "setWord": {
      const words = { ...m.words };
      if (a.edit === null) delete words[String(a.index)]; else words[String(a.index)] = a.edit;
      return { ...m, words };
    }
    case "setStyle": return { ...m, style: { ...m.style, overrides: { ...m.style.overrides, [a.field]: a.value } } };
    case "resetStyle": {
      const overrides = { ...m.style.overrides };
      delete overrides[a.field];
      return { ...m, style: { ...m.style, overrides } };
    }
    case "setTemplate": {
      // les autres réglages repartent de ceux du nouveau modèle ; l'interrupteur des sous-titres et la zone de
      // webcam choisie sont gardés (avec la mise en page webcam + jeu qu'elle impose)
      const o = m.style.overrides, keep: Record<string, unknown> = {};
      if ("subtitles" in o) keep.subtitles = o.subtitles;
      if (m.cam_box && m.cam_box.length === 4) keep.layout = "camsplit";
      // autre mise en page de modèle (classique ↔ webcam + jeu) : les recadrages manuels repartent de zéro, sinon
      // ils masqueraient celle du nouveau modèle
      return { ...m, style: { template: a.name, overrides: keep }, ...(a.dropFraming ? { framing: [] } : {}) };
    }
    case "setCamBox": {
      // zone choisie : mise en page webcam en haut + jeu en bas ; [] : pas de webcam ; null : celle de la vidéo
      if (a.box && a.box.length === 4)
        return { ...m, cam_box: a.box, style: { ...m.style, overrides: { ...m.style.overrides, layout: "camsplit" } } };
      if (a.box === null) {     // retour à la zone de la vidéo et au cadrage du modèle
        const overrides = { ...m.style.overrides };
        delete overrides.layout;
        return { ...m, cam_box: null, style: { ...m.style, overrides } };
      }
      return { ...m, cam_box: a.box };
    }
    case "setTitle": return { ...m, title: { ...m.title, ...a.patch } };
    case "setKeyword": return { ...m, hook_keyword: a.word };
    case "addItem": return { ...m, [a.key]: [...list(m, a.key), a.item] };
    case "updateItem": return { ...m, [a.key]: list(m, a.key).map((it, i) => (i === a.index ? { ...it, ...a.patch } : it)) };
    case "removeItem": return { ...m, [a.key]: list(m, a.key).filter((_, i) => i !== a.index) };
    case "setVoiceVolume": return { ...m, voice_volume: a.value };
    case "setFraming": return { ...m, framing: a.framing };
    case "setWords": return { ...m, words: a.words };
    case "setList": return { ...m, [a.key]: a.items };
    case "batch": return a.actions.reduce(reduce, m);
    case "setSplits": return { ...m, splits: [...a.splits].sort((x, y) => x - y) };
    case "setMarkers": return { ...m, markers: [...a.markers].sort((x, y) => x - y) };
  }
}

export interface History { past: Montage[]; present: Montage; future: Montage[] }
/** `merge: true` remplace l'état courant sans nouvelle entrée d'historique (mouvements suivants d'un même glisser). */
export type HistoryAction = (Action & { merge?: boolean }) | { type: "undo" } | { type: "redo" } | { type: "reset"; montage: Montage };
const LIMIT = 200;

export function historyReducer(h: History, a: HistoryAction): History {
  if (a.type === "undo") return h.past.length ? { past: h.past.slice(0, -1), present: h.past[h.past.length - 1], future: [h.present, ...h.future] } : h;
  if (a.type === "redo") return h.future.length ? { past: [...h.past, h.present], present: h.future[0], future: h.future.slice(1) } : h;
  if (a.type === "reset") return { past: [], present: a.montage, future: [] };
  const next = reduce(h.present, a);
  if (next === h.present) return h;
  if ("merge" in a && a.merge) return { ...h, present: next };
  return { past: [...h.past, h.present].slice(-LIMIT), present: next, future: [] };
}
