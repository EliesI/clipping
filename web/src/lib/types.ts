export type Layout = "S0" | "S1" | "DUO" | "STACK" | "FIT" | "GAME";
export interface Shot { a: number; b: number; layout: Layout[]; x: number[]; zoom: number[];
  sx: number[][] | null; sy: number[][] | null; size: number[] | null; box: number[] | null; gx?: number[] | null;
  y?: (number | null)[] | null; panels?: (number[][] | null)[] | null;
  fx?: (number | null)[] | null;   // centre de la personne suivie (clic de l'éditeur), calculé à l'analyse
}
export interface Plan { start: number; end: number; fps: number; fps_str: string; src_w: number; src_h: number;
  frames: number; shots: Shot[];
  follows?: number[][];   // suivis calculés dans ce plan : [début, fin, instant, x, y]
}
export interface Word { w: string; s: number; e: number; p: number; }
export interface FontInfo { label: string; ass: string; bold: boolean; scale: number; }
/** Segment de cadrage du montage. `y` : centre vertical du cadre unique (absent : en haut) ; `panels` : cadres de
 * l'écran partagé choisis à la main, `[cx, cy, largeur]` normalisés, du haut vers le bas. */
export interface FramingSegment { start: number; end: number; layout?: Layout | null; x?: number | null; zoom?: number | null;
  y?: number | null; panels?: number[][] | null;
  /** Personne à suivre : [instant source, x, y] normalisés, calculée à la prochaine analyse. */
  follow?: number[] | null;
  /** Mise en page réglée à la main (au plus 6 zones, la dernière devant) ; null : automatique. */
  zones?: ZoneSlot[] | null;
  /** Hors des zones : image floutée (défaut) ou noir. */
  background?: "blur" | "black" | null; }
export type ZoneRole = "main" | "p0" | "p1" | "image" | "game" | "cam";
/** Zone d'une mise en page : destination [x, y, l, h] en px de sortie (entiers) ; source [x, y, l, h] normalisée,
 * ou null (automatique : suit l'analyse, au format de la destination). */
export interface ZoneSlot { role: ZoneRole; dst: number[]; src: number[] | null; }
/** Incrustation : rectangle (normalisé) de la vidéo d'origine, ou d'une image importée (`asset` : logo, PNG
 * transparent compris ; `src` facultatif, image entière par défaut), collé sur la sortie (px) pendant [start, end[
 * (temps source), avec un fondu d'entrée et de sortie de `fade` s (0 à 3). */
export interface Overlay { start: number; end: number; src?: number[]; dst: number[]; asset?: string | null; fade?: number; }
/** Phrase affichée par le rendu (accroche ou groupe de sous-titres) : indices des mots dans la transcription. */
export interface Phrase { kind: "hook" | "subtitle"; words: number[]; start: number; end: number; }
export interface WordEdit { text?: string | null; start?: number | null; end?: number | null; hidden?: boolean;
  group?: number | null; }
export interface Band { start: number; end: number; text: string; y: number; font: string; bold: boolean; size: number;
  /** centre horizontal (bandeau ajusté au texte) ; absent : centré */ x?: number | null;
  color: string; background: string; padding: number; full_width: boolean; }
export interface Broll { start: number; end: number; asset: string; fit: "cover" | "contain"; sound: boolean; offset: number; }
export interface Music { start: number; end: number; asset: string; offset: number; volume: number; }
/** Passage retiré à l'intérieur du clip (temps source). */
export interface Cut { start: number; end: number; }
export interface Montage {
  trim: { start: number; end: number };
  framing: FramingSegment[];
  words: Record<string, WordEdit>;
  style: { template: string; overrides: Record<string, unknown> };
  title: { text?: string | null; enabled?: boolean | null };
  hook_keyword: string | null;
  bands: Band[]; broll: Broll[]; music: Music[];
  overlays?: Overlay[];        // incrustations (au plus 20, la dernière devant)
  voice_volume: number;
  cam_box?: number[] | null;   // zone de webcam choisie ([] : pas de webcam ; absente : celle de la vidéo)
  cuts: Cut[];                 // passages retirés à l'intérieur du clip
  splits?: number[];           // points de coupe du clip (touche C) : morceaux qu'on peut supprimer
  markers?: number[];          // repères de la timeline (touche M), temps source
}
export interface EditorData {
  clip: { id: number; start: number; end: number; title: string; hook_keyword: string | null; template: string; state: string;
    /** Nouveaux rendus encore permis depuis l'éditeur (null : sans limite). */
    renders_left?: number | null };
  video: { id: number; width: number; height: number; fps: number; duration: number; title: string | null;
    cam_box?: number[] | null };
  plan: Plan | null; stack_spans: [number, number][];
  /** Repères de rythme : signaux datés du moment (pics de chat, son, « clip » crié…), temps source. */
  beats?: { t: number; kind: string; strength: number; detail: string }[];
  words: Word[]; word_offset: number;
  templates: Record<string, Record<string, unknown>>;
  fonts: FontInfo[]; font_files: string[];
  montage: Montage | null; version: number; assets: string[]; source_available: boolean;
}
export interface RenderStatus {
  tasks: { id: number; kind: string; state: string; error: string | null }[];
  render_url: string | null; warnings: string[]; qa_score: number | null;
}
