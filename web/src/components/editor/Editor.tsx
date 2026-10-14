"use client";
import { useCallback, useEffect, useEffectEvent, useMemo, useReducer, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { AlertTriangle, ArrowLeft, Captions, CircleHelp, ChevronDown, Crop, Heading, ImagePlus, Loader2, Music, Palette, Pause, PictureInPicture2, Play, Plus, RectangleVertical, Redo2, RotateCcw,
  ScissorsLineDashed, SkipBack, TextQuote, Type, Undo2, Volume2, VolumeX, Webcam } from "lucide-react";
import { toast } from "sonner";
import EmptyState from "@/components/app/EmptyState";
import { Button } from "@/components/ui/button";
import { getPathname } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { assetUrl, fetchEditor, putVideoCam } from "@/lib/api";
import { imageSize } from "@/lib/images";
import { historyReducer, initialMontage, reduce, type Action, type HistoryAction } from "@/lib/montage";
import type { Msg } from "@/lib/msg";
import { apiErrorMsg, fmtTime, newBand, renderBlocked, saveLabel, styleValue, titleBar } from "@/lib/panels";
import { shiftAss, type ElementId } from "@/lib/stage";
import { composeAt } from "@/lib/compose";
import { normRect } from "@/lib/framing";
import { MAX_OVERLAYS, newLogo, newOverlay, overlayImage, overlayIndex, overlaySource, zoneIndex, zoneSource } from "@/lib/zones";
import { isFieldTarget, isScrollRegionTarget, shortcutFor } from "@/lib/shortcuts";
import { buildItems, deleteSelection, editPoints, nextEditPoint, splitAt, toggleMarker } from "@/lib/timeline";
import { cutFrame, keptDuration, outOffset } from "@/lib/cuts";
import type { EditorData } from "@/lib/types";
import { useAutosave } from "@/lib/useAutosave";
import { usePreviewAss } from "@/lib/usePreviewAss";
import { revertToOriginal } from "@/lib/revert";
import { effectiveLayout, templateAction, templateConfig } from "@/lib/layout";
import { useRender } from "@/lib/useRender";
import { commonLayout, segmentAt, targetsFor, updateTargets, withLayout, type Target } from "@/lib/reframe";
import type { Layout } from "@/lib/types";
import AddPanel from "./AddPanel";
import FramingPanel from "./FramingPanel";
import MontagePanel from "./MontagePanel";
import { Range } from "./fields";
import EditorLayout, { type PanelId } from "./EditorLayout";
import HelpPanel from "./HelpPanel";
import Inspector from "./Inspector";
import LayoutIcon from "./LayoutIcon";
import LayoutMenu, { useLayoutLabel } from "./LayoutMenu";
import LogoMenu from "./LogoMenu";
import PhrasesPanel from "./PhrasesPanel";
import Preview from "./Preview";
import ReframeDialog from "./ReframeDialog";
import StageOverlay, { StageTools, type Live } from "./StageOverlay";
import TimelineMenu, { type MenuAt } from "./TimelineMenu";
import CamPicker, { SourcePicker } from "./CamPicker";
import ExportButton from "./ExportButton";
import TikTokLink from "./TikTokLink";
import Transcript from "./Transcript";
import StylePanel from "./StylePanel";
import Timeline from "./Timeline";
import type { Selection } from "./Timeline";
import { useMsg } from "./useMsg";

export default function Editor({ clipId }: { clipId: number }) {
  const t = useTranslations("editor");
  const tm = useMsg();
  const locale = useLocale() as Locale;
  const [data, setData] = useState<EditorData | null>(null);
  const [error, setError] = useState<Msg | null>(null);
  useEffect(() => {
    fetchEditor(clipId).then(setData).catch((e) => setError(apiErrorMsg(e)));
  }, [clipId]);
  // après l'analyse de nouvelles bornes : plan et écrans partagés possibles à jour ; le corps de l'éditeur
  // reste monté, son montage et son historique sont gardés
  const reload = useCallback(() => { fetchEditor(clipId).then(setData).catch(() => {}); }, [clipId]);
  // retour à la version originale : données relues et corps remonté (montage, historique et enregistrement neufs)
  const [generation, setGeneration] = useState(0);
  const restart = useCallback(() => {
    fetchEditor(clipId).then((d) => { setData(d); setGeneration((g) => g + 1); }).catch(() => {});
  }, [clipId]);
  if (error) return (
    <div className="p-4 md:p-6">
      <EmptyState icon={AlertTriangle} title={t("openFailed")} description={tm(error)}
        action={<Button asChild variant="secondary">
          {/* chargement complet : la liste ne doit pas hériter des en-têtes COEP de l'éditeur (miniatures bloquées) */}
          <a href={getPathname({ href: "/app/clips", locale })}>{t("backToClips")}</a></Button>} />
    </div>
  );
  if (!data) return (
    <p className="flex items-center justify-center gap-2 p-6 text-sm text-ink-muted" role="status">
      <Loader2 className="size-4 animate-spin" aria-hidden="true" />{t("loading")}
    </p>
  );
  return <EditorBody key={generation} clipId={clipId} data={data} onReload={reload} onRestart={restart} />;
}

const LISTEN_KEY = "clipy.editor.listenVolume";

// Monté une fois les données chargées : l'état du montage et l'enregistrement démarrent donc sur le bon montage.
function EditorBody({ clipId, data, onReload, onRestart }:
  { clipId: number; data: EditorData; onReload: () => void; onRestart: () => void }) {
  const t = useTranslations("editor");
  const tm = useMsg();
  const locale = useLocale();
  const [history, rawDispatch] = useReducer(historyReducer, data, (d) => ({ past: [], present: initialMontage(d), future: [] }));
  const montage = history.present;
  const readOnly = !data.source_available;
  const [playing, setPlaying] = useState(false);
  // volume d'écoute de l'aperçu (pas celui du rendu) : bas par défaut, mémorisé dans le navigateur
  const [listen, setListenState] = useState<number>(() => {
    try { const v = Number(localStorage.getItem(LISTEN_KEY)); return localStorage.getItem(LISTEN_KEY) === null || Number.isNaN(v) ? 0.4 : v; }
    catch { return 0.4; }
  });
  const setListen = (v: number) => {
    setListenState(v);
    try { localStorage.setItem(LISTEN_KEY, String(v)); } catch { /* non mémorisé */ }
  };
  const [time, setTime] = useState(montage.trim.start);
  // survol d'une carte de modèle : aperçu en direct avec ce modèle, sans rien enregistrer ni toucher à l'historique
  const [hoverTemplate, setHoverTemplate] = useState<string | null>(null);
  const shown = useMemo(() => (hoverTemplate && hoverTemplate !== montage.style.template
    ? reduce(montage, templateAction(data, montage, hoverTemplate)) : montage), [hoverTemplate, montage, data]);
  const subs = usePreviewAss(clipId, shown, hoverTemplate ? 80 : 150);
  // élément texte glissé sur l'aperçu : ASS décalé localement jusqu'à ce que le serveur renvoie le nouveau
  // (valable pour l'ASS sur lequel il a été calculé : un nouvel ASS du serveur l'annule)
  // (valable pour la réponse du serveur sur laquelle il a été calculé : toute nouvelle réponse l'annule, même
  // identique — annuler un glisser renvoie l'ASS d'avant)
  const [liveRaw, setLiveRaw] = useState<(Live & { subs: object }) | null>(null);
  const live = liveRaw && subs && liveRaw.subs === subs ? liveRaw : null;
  const setLive = useCallback((l: Live | null) => setLiveRaw(l && subs ? { ...l, subs } : null), [subs]);
  // élément sélectionné sur l'aperçu (sa barre contextuelle est au-dessus de l'image) et texte édité sur place
  // (un bandeau ajouté ou retiré ailleurs décale les numéros : la sélection d'un bandeau tombe alors)
  // (de même pour une incrustation)
  const overlayCount = montage.overlays?.length ?? 0;
  const [stageSelRaw, setStageSelRaw] = useState<{ id: ElementId; bands: number; overlays: number } | null>(null);
  const stageSel = stageSelRaw && (!stageSelRaw.id.startsWith("band") || stageSelRaw.bands === montage.bands.length)
    && (!stageSelRaw.id.startsWith("overlay") || stageSelRaw.overlays === overlayCount) ? stageSelRaw.id : null;
  const setStageSel = useCallback((id: ElementId | null, overlays?: number) =>
    setStageSelRaw(id ? { id, bands: montage.bands.length, overlays: overlays ?? overlayCount } : null),
  [montage.bands.length, overlayCount]);
  const [stageEditing, setStageEditing] = useState<ElementId | null>(null);
  const shownAss = useMemo(() => (subs && live ? shiftAss(subs.ass, live.name, live.dx, live.dy, live.scale) : subs?.ass ?? null),
    [subs, live]);
  const save = useAutosave(clipId, montage, data.version);
  const pending = montage !== save.saved;
  const onEnded = useCallback(() => setPlaying(false), []);
  const [selected, setSelected] = useState<Selection>(null);
  const [tab, setTabState] = useState<PanelId | null>("subtitles");
  // changer d'onglet referme les réglages du bloc choisi dans la timeline
  const setTab = useCallback((id: PanelId | null) => { setTabState(id); setSelected(null); }, []);
  const [assets, setAssets] = useState(data.assets);
  const onAsset = useCallback((name: string) => setAssets((a) => (a.includes(name) ? a : [...a, name].sort())), []);
  const onSelect = useCallback((s: Selection) => { setSelected(s); }, []);

  // recadrage et mise en page depuis l'aperçu : segments sélectionnés dans la timeline, sinon celui sous la tête
  const [reframe, setReframe] = useState<Target | null>(null);
  const [camOpen, setCamOpen] = useState(false);
  // source d'une zone ou d'une incrustation choisie sur l'image d'origine ; "new" : nouvelle incrustation (« + Zone ») ;
  // `image` : incrustation d'une image importée, rognée sur cette image
  const [sourcePick, setSourcePick] = useState<{ id: ElementId | "new"; aspect: number | null; initial: number[] | null;
    image?: { url: string; w: number; h: number } } | null>(null);
  const [menuAt, setMenuAt] = useState<MenuAt | null>(null);
  const targets = useMemo(() => targetsFor(data, montage, selected, time), [data, montage, selected, time]);
  const camsplit = effectiveLayout(data, montage).kind === "camsplit";
  const layoutLabel = useLayoutLabel();
  const canFrame = !readOnly && !!data.plan;
  const openReframe = (ts: Target[] = targets) => {
    const target = ts.length === 1 ? ts[0] : segmentAt(data, montage, time);
    if (canFrame && target) { setPlaying(false); setReframe(target); }
  };
  const setLayouts = (ts: Target[], layout: Layout | null) => {
    if (canFrame && ts.length) dispatch({ type: "setFraming", framing: updateTargets(montage, ts, (s) => withLayout(data, s, layout)) });
  };

  // Toute retouche passe par `dispatch` (rien en lecture seule). `edit` regroupe les modifications successives
  // d'un même champ (frappe, curseur) en une seule annulation ; quitter le champ clôt le regroupement.
  const lastField = useRef<string | null>(null);
  const dispatch = useCallback((a: HistoryAction) => {
    if (readOnly) return;
    lastField.current = null;
    rawDispatch(a);
  }, [readOnly]);
  const edit = useCallback((key: string, a: Action) => {
    if (readOnly) return;
    rawDispatch({ ...a, merge: lastField.current === key });
    lastField.current = key;
  }, [readOnly]);
  const endEdit = useCallback(() => { lastField.current = null; }, []);

  // Un déplacement demandé met la lecture en pause. À l'arrêt, l'aperçu remonte la position où la vidéo
  // s'est arrêtée : on l'ignore tant que le déplacement demandé n'est pas appliqué, sinon elle l'écraserait.
  // Vrai au montage : la vidéo pas encore chargée remonterait 0 au lieu du début du clip.
  const seeking = useRef(true);
  const onSeek = useCallback((t: number) => { seeking.current = true; setPlaying(false); setTime(t); }, []);
  const onTime = useCallback((t: number) => { if (!seeking.current) setTime(t); }, []);
  // effet du parent : il passe après ceux de l'aperçu, qui a donc déjà calé la vidéo sur la position demandée
  useEffect(() => { seeking.current = false; }, [time, playing]);

  // version originale : uniquement s'il y a quelque chose à défaire, après confirmation
  const [reverting, setReverting] = useState(false);
  const [rendering, setRendering] = useState(false);
  const canRevert = !readOnly && !reverting && !rendering && (data.montage !== null || history.past.length > 0 || save.version !== data.version);
  const revert = async () => {
    if (!window.confirm(t("revertConfirm"))) return;
    setReverting(true);
    try {
      await revertToOriginal(clipId, save.version, data.montage !== null || save.version !== data.version);
      onRestart();
    } catch (e) {
      toast.error(tm(apiErrorMsg(e)));
      setReverting(false);
    }
  };

  // vitesse de lecture : L l'augmente (×1, ×1,5, ×2), K met en pause et la remet à ×1
  const [rate, setRate] = useState(1);
  const editPts = useMemo(() => editPoints(buildItems(data, montage), montage), [data, montage]);

  const togglePlay = () => {
    if (playing) { setPlaying(false); return; }
    // hors du clip (ou à sa fin) : la lecture repart du début du clip
    if (time < montage.trim.start || time >= montage.trim.end - 0.05) onSeek(montage.trim.start);
    setPlaying(true);
  };

  // glisser en cours dans la timeline : annuler / rétablir sont ignorés (il fusionne ses mouvements dans l'historique)
  const dragging = useRef(false);
  const onDragChange = useCallback((d: boolean) => { dragging.current = d; }, []);

  const onKey = useEffectEvent((ev: KeyboardEvent) => {
    const el = ev.target as HTMLElement | null;
    const inField = isFieldTarget(el);
    const action = shortcutFor(ev, { inField, dragging: dragging.current, inScrollRegion: isScrollRegionTarget(el) });
    if (!action) return;
    ev.preventDefault();
    // Espace sur un bouton qui a le focus le cliquerait aussi au relâchement : on lui retire le focus
    if (el instanceof HTMLButtonElement) el.blur();
    const fps = data.plan?.fps ?? data.video.fps;
    switch (action) {
      case "play": togglePlay(); break;
      case "prev": onSeek(Math.max(0, time - 1 / fps)); break;
      case "next": onSeek(Math.min(data.video.duration, time + 1 / fps)); break;
      case "cut": {   // sélection : ses éléments ; sinon toutes les pistes, à la tête de lecture
        const a = splitAt(data.plan, montage, selected, time);
        if (a) { dispatch(a); if (selected) setSelected(null); }
        break;
      }
      case "reframe": openReframe(); break;
      case "pause": setPlaying(false); setRate(1); break;
      case "faster":
        if (!playing) { setRate(1); togglePlay(); } else setRate((r) => (r < 1.5 ? 1.5 : 2));
        break;
      case "rewind": onSeek(Math.max(montage.trim.start, time - 2)); break;
      case "back1s": onSeek(Math.max(0, time - 1)); break;
      case "fwd1s": onSeek(Math.min(data.video.duration, time + 1)); break;
      case "prevEdit": case "nextEdit": {
        const p = nextEditPoint(editPts, time, action === "nextEdit" ? 1 : -1);
        if (p !== null) onSeek(p);
        break;
      }
      case "markIn": case "markOut": {   // le clip garde au moins 5 s
        const start = action === "markIn" ? time : montage.trim.start, end = action === "markOut" ? time : montage.trim.end;
        if (end - start >= 5) dispatch({ type: "setTrim", start: Math.round(start * 1000) / 1000, end: Math.round(end * 1000) / 1000 });
        else toast.error(t("tooShortTrim"));
        break;
      }
      case "marker": dispatch({ type: "setMarkers", markers: toggleMarker(montage, time) }); break;
      case "delete": {
        const a = deleteSelection(selected, buildItems(data, montage), montage);
        if (a) { dispatch(a); setSelected(null); }
        break;
      }
      case "undo": dispatch({ type: "undo" }); break;
      case "redo": dispatch({ type: "redo" }); break;
    }
  });
  useEffect(() => {
    const handler = (ev: KeyboardEvent) => onKey(ev);
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  const styleProps = { data, montage, dispatch, edit, time, onHoverTemplate: setHoverTemplate, readOnly, setCamOpen };
  const render = useRender(clipId, onReload);

  const label = saveLabel(save.state, save.messages, pending);
  const blocked = renderBlocked({ readOnly, state: save.state, pending,
    untouched: data.montage === null && save.version === data.version });
  const labelText = label ? tm(label) : "";

  // zone de la webcam : appliquée au montage, et à tous les clips de la vidéo si la case est cochée
  const shareCam = (box: number[] | null, all: boolean) => {
    if (all) putVideoCam(data.video.id, box).catch(() => toast.error(t("cam.failed")));
  };
  const band = subs?.band ?? 0;
  // taille des images des incrustations (zoom à la molette, rognage, logo au format de l'image)
  const [imageSizes, setImageSizes] = useState<Record<string, number[]>>({});
  const withImage = (asset: string, fn: (w: number, h: number) => void) => {
    imageSize(assetUrl(clipId, asset)).then(([w, h]) => {
      setImageSizes((s) => (s[asset] ? s : { ...s, [asset]: [w, h] }));
      fn(w, h);
    }).catch(() => toast.error(t("logo.loadFailed", { name: asset })));
  };
  const overlayAssets = useMemo(() => [...new Set((montage.overlays ?? []).flatMap((o) => (o.asset ? [o.asset] : [])))],
    [montage.overlays]);
  useEffect(() => {
    for (const a of overlayAssets) imageSize(assetUrl(clipId, a))
      .then((size) => setImageSizes((s) => (s[a] ? s : { ...s, [a]: size }))).catch(() => {});
  }, [overlayAssets, clipId]);
  const addLogo = (asset: string) => withImage(asset, (w, h) => {
    const n = montage.overlays?.length ?? 0;
    if (n >= MAX_OVERLAYS) return;
    dispatch({ type: "addItem", key: "overlays", item: newLogo(asset, w, h, montage.trim) });
    setStageSel(`overlay${n}`, n + 1);
  });
  const changeImage = (i: number, asset: string) => withImage(asset, (w, h) => {
    const a = overlayImage(montage, i, asset, w, h);
    if (a) dispatch(a);
  });
  const openSource = (id: ElementId | "new") => {
    if (readOnly || !data.source_available) return;
    setPlaying(false);
    if (id === "new") { setSourcePick({ id, aspect: null, initial: null }); return; }
    const o = montage.overlays?.[overlayIndex(id)];
    if (o?.asset) {
      const url = assetUrl(clipId, o.asset);
      withImage(o.asset, (w, h) => setSourcePick({ id, aspect: null, initial: normRect(o.src ?? [0, 0, 1, 1], w, h), image: { url, w, h } }));
      return;
    }
    if (o) { setSourcePick({ id, aspect: null, initial: normRect(o.src ?? [0, 0, 1, 1], data.video.width, data.video.height) }); return; }
    const c = composeAt(data, montage, time, band), z = c?.scene.placements[zoneIndex(id)];
    if (!c || !z) return;
    // webcam du format webcam + jeu, mise en page automatique : c'est la zone de webcam du clip qu'on choisit
    if (z.role === "cam" && c.mode === "camsplit" && !c.zoned) { setCamOpen(true); return; }
    setSourcePick({ id, aspect: z.dst[2] / z.dst[3], initial: z.src });
  };
  const applySource = (src: number[]) => {
    const pick = sourcePick;
    setSourcePick(null);
    if (!pick) return;
    const w = pick.image?.w ?? data.video.width, h = pick.image?.h ?? data.video.height;
    if (pick.id === "new") {
      dispatch({ type: "addItem", key: "overlays", item: newOverlay(src, w, h, time, montage.trim) });
      setStageSel(`overlay${overlayCount}`, overlayCount + 1);
      return;
    }
    const c = composeAt(data, montage, time, band);
    const a = pick.id.startsWith("overlay") ? overlaySource(montage, overlayIndex(pick.id), src, w, h)
      : c && zoneSource(data, montage, c, zoneIndex(pick.id), src);
    if (a) dispatch(a);
  };
  const needsAnalysis = subs?.notice?.key === "editor.preview.pending";
  const analyze = async () => {
    try { await render.start("analyze"); } catch (e) { toast.error(tm(apiErrorMsg(e))); }
  };
  const busy = !!render.step && !render.step.done;

  const header = (
    <>
      <header className="ed-top">
        {/* chargement complet, pas de navigation client : sinon la page du clip garde les en-têtes COEP de l'éditeur
            et les miniatures (stockage, autre origine) sont bloquées */}
        <a href={getPathname({ href: { pathname: "/app/clips/[id]", params: { id: String(clipId) } }, locale: locale as Locale })}
          className="ed-back-link" aria-label={t("backToClip")}><ArrowLeft aria-hidden="true" /></a>
        <h1 className="ed-title" title={data.clip.title}>{t("clipTitle", { id: data.clip.id, title: data.clip.title })}</h1>
        <div className="ed-actions">
          <span className="save-state" data-save={save.state} role="status" title={labelText}>{labelText}</span>
          <Button type="button" variant="ghost" size="icon" title={t("undoHint")} aria-label={t("undo")}
                  disabled={readOnly || history.past.length === 0} onClick={() => dispatch({ type: "undo" })}>
            <Undo2 aria-hidden="true" />
          </Button>
          <Button type="button" variant="ghost" size="icon" title={t("redoHint")} aria-label={t("redo")}
                  disabled={readOnly || history.future.length === 0} onClick={() => dispatch({ type: "redo" })}>
            <Redo2 aria-hidden="true" />
          </Button>
          <Button type="button" variant="outline" size="sm" title={t("revertHint")} aria-label={t("revert")}
                  disabled={!canRevert} onClick={() => { void revert(); }}>
            <RotateCcw aria-hidden="true" /><span className="max-sm:sr-only">{t("revert")}</span>
          </Button>
          <ExportButton render={render} blocked={blocked} onRunning={setRendering} rendersLeft={data.clip.renders_left ?? null} />
          <TikTokLink clipId={clipId} disabled={rendering} />
        </div>
      </header>
      {readOnly && <div className="ed-banner" role="status">{t("readOnly")}</div>}
      {save.state === "conflict" && (
        <div className="ed-banner" role="alert">
          {t("conflict")}
          <Button type="button" variant="outline" size="sm" onClick={() => window.location.reload()}>{t("reload")}</Button>
        </div>
      )}
    </>
  );

  // éléments masqués, remis par une puce au-dessus de l'aperçu (le titre d'un modèle sans titre est aussi activé)
  const titleHidden = montage.title.enabled === false || titleBar(data, montage).enabled === false;
  const subsHidden = styleValue(data, montage, "subtitles") === false;
  const showTitle = () => {
    const actions: Action[] = [{ type: "setTitle", patch: { enabled: true } }];
    if (titleBar(data, montage).enabled === false)
      actions.push({ type: "setStyle", field: "title_bar", value: { ...((montage.style.overrides.title_bar ?? {}) as object), enabled: true } });
    dispatch({ type: "batch", actions });
  };

  // incrustation d'image sélectionnée : « Changer l'image » dans sa barre
  const selImage = stageSel ? montage.overlays?.[overlayIndex(stageSel)]?.asset : null;
  const imageMenu = selImage && stageSel ? (
    <LogoMenu clipId={clipId} assets={assets} onAsset={onAsset} current={selImage}
              onPick={(a) => changeImage(overlayIndex(stageSel), a)}
              trigger={<button type="button" className="stage-btn stage-btn-text" title={t("stage.changeImage")}>
                <ImagePlus aria-hidden="true" />{t("stage.changeImage")}
              </button>} />
  ) : undefined;

  // barre d'outils de l'aperçu (format, mise en page, zone webcam, recadrage) et l'aperçu lui-même
  const preview = (
    <>
      <div className="ed-stage-bar" role="toolbar" aria-label={t("stageBar")}>
        <span className="ed-chip" aria-label={t("format")}><RectangleVertical aria-hidden="true" /><span className="ed-chip-label">9:16</span></span>
        {canFrame && (
          <LayoutMenu targets={targets} camsplit={camsplit} onLayout={(l) => setLayouts(targets, l)}
                      onReframe={() => openReframe()}
                      trigger={
                        <button type="button" className="ed-chip" title={t("reframe.menuHint")}>
                          <LayoutIcon layout={camsplit ? "CAM" : commonLayout(targets) ?? "auto"} className="ed-layout-icon" />
                          <span className="ed-chip-label">{t("layoutChip", { layout: camsplit ? t("reframe.camsplit") : layoutLabel(targets) })}</span>
                          <ChevronDown aria-hidden="true" />
                        </button>
                      } />
        )}
        <button type="button" className="ed-chip" disabled={!canFrame} title={t("reframe.dblClick")} onClick={() => openReframe()}>
          <Crop aria-hidden="true" /><span className="ed-chip-label">{t("reframe.open")}</span>
        </button>
        <button type="button" className="ed-chip" disabled={readOnly || !data.source_available} title={t("style.camZoneHelp")}
                onClick={() => setCamOpen(true)}>
          <Webcam aria-hidden="true" /><span className="ed-chip-label">{t("webcam")}</span>
        </button>
        {!readOnly && (titleHidden || subsHidden) && (<>
          {titleHidden && (
            <button type="button" className="ed-chip" title={t("stage.addTitleHint")} onClick={showTitle}>
              <Plus aria-hidden="true" /><Heading aria-hidden="true" /><span className="ed-chip-label">{t("stage.addTitle")}</span>
            </button>
          )}
          {subsHidden && (
            <button type="button" className="ed-chip" onClick={() => dispatch({ type: "setStyle", field: "subtitles", value: true })}>
              <Plus aria-hidden="true" /><Captions aria-hidden="true" /><span className="ed-chip-label">{t("stage.addSubs")}</span>
            </button>
          )}
        </>)}
        {!readOnly && (
          <button type="button" className="ed-chip" title={t("stage.addTextHint")}
                  onClick={() => dispatch({ type: "addItem", key: "bands",
                    item: { ...newBand(Math.max(montage.trim.start, Math.min(time, montage.trim.end - 1)), montage.trim, t("add.bandDefault")),
                            y: 900, full_width: false } })}>
            <Plus aria-hidden="true" /><Type aria-hidden="true" /><span className="ed-chip-label">{t("stage.addText")}</span>
          </button>
        )}
        {!readOnly && (
          <button type="button" className="ed-chip" title={t("stage.addZoneHint")} disabled={!data.source_available || overlayCount >= MAX_OVERLAYS}
                  onClick={() => openSource("new")}>
            <Plus aria-hidden="true" /><PictureInPicture2 aria-hidden="true" /><span className="ed-chip-label">{t("stage.addZone")}</span>
          </button>
        )}
        {!readOnly && (
          <LogoMenu clipId={clipId} assets={assets} onAsset={onAsset} onPick={addLogo}
                    trigger={
                      <button type="button" className="ed-chip" title={t("logo.addHint")} disabled={overlayCount >= MAX_OVERLAYS}>
                        <Plus aria-hidden="true" /><ImagePlus aria-hidden="true" /><span className="ed-chip-label">{t("logo.add")}</span>
                      </button>
                    } />
        )}
        {needsAnalysis && (
          <Button type="button" size="sm" disabled={!!blocked || busy} title={t("render.analyzeHint")} onClick={() => { void analyze(); }}>
            {t("render.analyze")}
          </Button>
        )}
      </div>
      {!readOnly && (
        <div className="ed-context-bar">
          {stageSel ? (
            <StageTools data={data} montage={montage} boxes={subs?.boxes ?? null} dispatch={dispatch} id={stageSel}
                        onEdit={() => { setPlaying(false); setStageEditing(stageSel); }} onDone={() => setStageSel(null)}
                        onReframe={() => openReframe()} onCam={() => setCamOpen(true)}
                        time={time} band={band} onSource={openSource}
                        imageMenu={imageMenu}
                        layoutMenu={canFrame ? (
                          <LayoutMenu targets={targets} camsplit={camsplit} onLayout={(l) => setLayouts(targets, l)}
                                      onReframe={() => openReframe()}
                                      trigger={<button type="button" className="stage-btn stage-btn-text" title={t("reframe.menuHint")}>
                                        <LayoutIcon layout={camsplit ? "CAM" : commonLayout(targets) ?? "auto"} className="ed-layout-icon" />
                                        {camsplit ? t("reframe.camsplit") : layoutLabel(targets)}
                                        <ChevronDown aria-hidden="true" />
                                      </button>} />) : undefined} />
          ) : <p className="stage-idle">{t("stage.idle")}</p>}
        </div>
      )}
      <div className="ed-preview">
        <Preview data={data} montage={shown} ass={shownAss} band={subs?.band ?? 0} playing={playing}
                 time={time} onTime={onTime} onEnded={onEnded} listen={listen} rate={rate}>
          <StageOverlay data={data} montage={montage} boxes={hoverTemplate ? null : subs?.boxes ?? null} band={subs?.band ?? 0}
                        time={time} outTime={data.plan ? outOffset(time, cutFrame(data.plan, montage)) : time - montage.trim.start}
                        readOnly={readOnly} dispatch={dispatch} edit={edit} endEdit={endEdit} live={live} onLive={setLive}
                        onPause={() => setPlaying(false)} onReframe={() => openReframe()} onCam={() => setCamOpen(true)}
                        onSource={openSource} imageSizes={imageSizes} selected={stageSel} onSelect={setStageSel} editing={stageEditing} onEditing={setStageEditing}
                        />
        </Preview>
      </div>
      {subs?.notice && <p className="preview-notice" role="status">{tm(subs.notice)}</p>}
    </>
  );

  // lecture, au centre de la barre de la timeline
  const transport = (
    <>
      <Button type="button" variant="ghost" size="icon" title={t("toStart")} aria-label={t("toStart")}
              onClick={() => onSeek(montage.trim.start)}><SkipBack aria-hidden="true" /></Button>
      <Button type="button" size="icon" title={t("playPause")} aria-label={playing ? t("pause") : t("play")}
              onClick={togglePlay}>{playing ? <Pause aria-hidden="true" /> : <Play aria-hidden="true" />}</Button>
      {rate !== 1 && <span className="ed-rate">×{rate}</span>}
      <span className="time">
        {fmtTime(Math.max(0, data.plan ? outOffset(time, cutFrame(data.plan, montage)) : time - montage.trim.start), locale)}
        {" / "}{fmtTime(keptDuration(montage), locale)}
      </span>
      <label className="listen" title={t("listenHint")}>
        <Button type="button" variant="ghost" size="icon" aria-label={listen > 0 ? t("mute") : t("unmute")}
                onClick={() => setListen(listen > 0 ? 0 : 0.4)}>
          {listen > 0 ? <Volume2 aria-hidden="true" /> : <VolumeX aria-hidden="true" />}
        </Button>
        <input type="range" className="ed-range" min={0} max={100} value={Math.round(listen * 100)} aria-label={t("listen")}
               onChange={(e) => setListen(Number(e.target.value) / 100)} />
      </label>
    </>
  );

  // une retouche en lecture seule est impossible : les champs sont désactivés ; quitter un champ clôt son regroupement
  const panel = (content: React.ReactNode) => (
    <fieldset className="ed-fieldset" disabled={readOnly} onBlur={endEdit}>{content}</fieldset>
  );
  const transcript = (
    <Transcript data={data} montage={montage} time={time} playing={playing} readOnly={readOnly}
                dispatch={dispatch} onSeek={onSeek} />
  );

  return (
    <EditorLayout header={header} preview={preview} transcript={transcript} tab={tab} onTab={setTab}
      transcriptLabel={t("tabs.transcript")} transcriptIcon={<TextQuote aria-hidden="true" />}
      panels={[
        { id: "subtitles", label: t("tabs.subtitles"), icon: <Captions aria-hidden="true" />, content: panel(<>
          <StylePanel part="subtitles" {...styleProps} />
          <PhrasesPanel data={data} montage={montage} phrases={subs ? subs.phrases : null} time={time}
                        dispatch={dispatch} onSeek={onSeek} />
        </>) },
        { id: "framing", label: t("tabs.framing"), icon: <Crop aria-hidden="true" />, content: panel(
          <FramingPanel montage={montage} targets={targets} camsplit={camsplit} disabled={!canFrame}
                        onLayout={(l) => setLayouts(targets, l)} onReframe={() => openReframe()}>
            <StylePanel part="framing" {...styleProps} />
          </FramingPanel>) },
        { id: "montage", label: t("tabs.montage"), icon: <ScissorsLineDashed aria-hidden="true" />, content: panel(
          <MontagePanel data={data} montage={montage} phrases={subs ? subs.phrases : null} time={time}
                        dispatch={dispatch} edit={edit} onSeek={onSeek} />) },
        { id: "style", label: t("tabs.style"), icon: <Palette aria-hidden="true" />, content: panel(
          <StylePanel part="style" {...styleProps} />) },
        { id: "media", label: t("tabs.media"), icon: <Music aria-hidden="true" />, content: panel(<>
          <AddPanel clipId={clipId} montage={montage} time={time} assets={assets} onAsset={onAsset}
                    dispatch={dispatch} onSelect={onSelect} />
          <Range label={t("voiceVolume")} min={0} max={1.5} step={0.01} value={montage.voice_volume}
                 format={(v) => `${Math.round(v * 100)} %`} onChange={(v) => edit("voice", { type: "setVoiceVolume", value: v })} />
        </>) },
        { id: "help", label: t("tabs.help"), icon: <CircleHelp aria-hidden="true" />, content: <HelpPanel /> },
      ]}
      selection={selected ? { onBack: () => setSelected(null), content: panel(
        <Inspector data={data} montage={montage} selected={selected} assets={assets} dispatch={dispatch} edit={edit}
                   onSelect={onSelect} />) } : null}
      timeline={<Timeline data={data} montage={montage} time={time} onSeek={onSeek} dispatch={dispatch} selected={selected}
                          onSelect={onSelect} onDragChange={onDragChange} transport={transport}
                          phrases={subs ? subs.phrases : null}
                          onMenu={readOnly ? undefined : setMenuAt} />}
      overlays={<>
        {reframe && (
          <ReframeDialog data={data} montage={montage} target={reframe} time={time} band={subs?.band ?? 0}
                         onClose={() => setReframe(null)}
                         onApply={(framing) => { dispatch({ type: "setFraming", framing }); setReframe(null); }}
                         onCamZone={() => { setReframe(null); setCamOpen(true); }} />
        )}
        {camOpen && (
          <CamPicker open videoId={data.video.id} time={time} width={data.video.width} height={data.video.height}
                     camH={templateConfig(data, montage).camsplit?.cam_h ?? 608}
                     initial={montage.cam_box ?? data.video.cam_box ?? null} onClose={() => setCamOpen(false)}
                     onApply={(box, all) => { dispatch({ type: "setCamBox", box }); shareCam(box, all); setCamOpen(false); }}
                     onNone={(all) => { dispatch({ type: "setCamBox", box: [] }); shareCam([], all); setCamOpen(false); }}
                     onReset={montage.cam_box != null ? () => { dispatch({ type: "setCamBox", box: null }); setCamOpen(false); } : undefined} />
        )}
        {sourcePick && (
          <SourcePicker videoId={data.video.id} time={time} width={sourcePick.image?.w ?? data.video.width}
                        height={sourcePick.image?.h ?? data.video.height} image={sourcePick.image?.url}
                        initial={sourcePick.initial} aspect={sourcePick.aspect} fresh={sourcePick.id === "new"}
                        onClose={() => setSourcePick(null)} onApply={applySource} />
        )}
        {menuAt && (
          <TimelineMenu at={menuAt} data={data} montage={montage} dispatch={dispatch} onSelect={onSelect}
                        onClose={() => setMenuAt(null)}
                        onLayout={canFrame ? (sel, l) => setLayouts(targetsFor(data, montage, sel, menuAt.time), l) : undefined}
                        onReframe={canFrame ? (sel) => openReframe(targetsFor(data, montage, sel, menuAt.time)) : undefined} />
        )}
      </>} />
  );
}
