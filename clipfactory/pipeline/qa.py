"""Étape qa : silence aux coupes (son source), retranscription des bornes (informative), images vides, débordement des sous-titres, volume, format ; planche d'images."""
import math
import re
import subprocess
import unicodedata
from collections.abc import Callable
from pathlib import Path

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory import blobstore
from clipfactory.config import TemplateConfig
from clipfactory.db.models import Clip, ClipState, Render, Task, Template
from clipfactory.errors import PermanentError
from clipfactory.media import probe, read_audio
from clipfactory.montage.store import get_montage
from clipfactory.pipeline.render.fonts import ass_em_scale, font_file, text_width  # noqa: F401 (réexportés)
from clipfactory.pipeline.render.prepare import (
    NeedsAnalysis, PrepareContext, check_analysed, context_for, prepare_from,
)
from clipfactory.pipeline.render.subtitles import group_font_size, group_words, layout_title, title_text
from clipfactory.pipeline.steps import run_local
from clipfactory.pipeline.words import words_between
from clipfactory.settings import get_settings
from clipfactory.storage import qa_key, read_transcript, source_key
from clipfactory.workspace import Workspace

Hear = Callable[[np.ndarray, str | None], list[str]]
PENALTIES = {"cut_start": 4, "cut_end": 4, "empty_frames": 3, "subtitle_overflow": 2, "loudness": 1, "format": 5, "no_words": 10}
BLOCKING = ("no_words", "cut_end", "cut_start", "empty_frames", "format", "subtitle_overflow")
# Seuls ces échecs rejettent le clip ; les autres (coupe dans le son, images vides, débordement) le livrent « à revoir »
# avec un avertissement : en stream ou en esport commenté, il n'y a souvent aucun silence où couper (décision 2026-10-03)
HARD_BLOCKING = ("no_words", "format")
MAX_EMPTY = 0.2
EDGE_S = 3.0
SR = 16000
WINDOW_S = 0.04        # fenêtre d'énergie de 40 ms, comme refine
SPEECH_PCTL = 90       # niveau de parole du clip : 90e centile des fenêtres
# Une coupe est propre si l'énergie à la coupe est au moins 18 dB sous le niveau de parole du clip :
# pause entre deux mots, souffle ou bruit de fond, mais pas une syllabe tranchée.
CUT_SILENCE_DB = 18.0
SILENT_CLIP_DB = -60.0  # clip muet (dBFS) : les coupes sont sans objet
NOISE_PCTL = 10        # bruit de fond de la pièce : 10e centile des fenêtres du clip
# Pièce bruyante (parole à peine 20 dB au-dessus du fond) : une coupe à 6 dB du bruit de fond est dans une pause,
# même si elle n'est pas 18 dB sous la parole.
NOISE_MARGIN_DB = 6.0
# Plafond de cette marge : sans pause dans le clip, le « bruit de fond » vaut le niveau de la parole ;
# une coupe doit alors rester au moins 10 dB sous la parole.
FLOOR_CAP_DB = 10.0


def norm(word: str) -> str:
    decomposed = unicodedata.normalize("NFKD", word.lower())
    return re.sub(r"[\W_]", "", "".join(c for c in decomposed if not unicodedata.combining(c)))


def _edit_distance_at_most_1(a: str, b: str) -> bool:
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    # une substitution (même longueur) ou une lettre en plus dans b
    return a[i + 1:] == b[i + 1:] if len(a) == len(b) else a[i:] == b[i + 1:]


def boundary_ok(expected: str, heard: list[str]) -> bool:
    """Mot attendu parmi les mots entendus ; une lettre d'écart tolérée sur les mots longs (homophones :
    « dépasser » / « dépassé »), égalité stricte sur les mots courts."""
    e = norm(expected)
    if not e:
        return False
    for h in map(norm, heard):
        if h == e or (min(len(h), len(e)) >= 5 and _edit_distance_at_most_1(e, h)):
            return True
    return False


def overflowing_groups(words, tpl: TemplateConfig, out_w: int = 1080, title: str | None = None) -> list[str]:
    """Groupes de sous-titres (et bandeau titre) qui dépasseraient de l'écran une fois rendus."""
    limit = out_w - 2 * tpl.margin_x
    out = []
    for g in group_words(words, tpl.words_per_group, tpl.max_chars) if tpl.subtitles else []:
        text = " ".join(x["t"] for x in g)
        if text_width(text, tpl.font_query, group_font_size(g, tpl)) * 1.08 + 2 * tpl.outline > limit:  # 1.08 : mot surligné agrandi
            out.append(text)
    if title_text(title, tpl) and tpl.title_bar.enabled:
        text, _, fits = layout_title(title_text(title, tpl), tpl.title_bar, out_w)
        if not fits:
            out.append("TITRE : " + text)
    return out


def loudness(path: Path) -> float:
    err = subprocess.run(["ffmpeg", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    values = re.findall(r"I:\s+(-?[\d.]+) LUFS", err)
    return float(values[-1]) if values else -70.0


def contact_sheet(video_path: Path, dst: Path, every_s: float = 1.5, cols: int = 10) -> None:
    rows = max(1, math.ceil(probe(video_path).duration / every_s / cols))
    vf = (f"fps=1/{every_s},scale=216:-1,drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
          f"text='%{{pts\\:hms}}':x=4:y=4:fontsize=14:fontcolor=yellow:box=1:boxcolor=black,tile={cols}x{rows}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video_path), "-vf", vf, "-frames:v", "1", str(dst)],
                   check=True)


def evaluate(first_ok: bool, last_ok: bool, fallback_ratio: float, overflows: list[str], lufs: float,
             fmt_ok: bool, has_words: bool = True) -> tuple[float, dict]:
    checks = {"no_words": has_words, "cut_start": first_ok, "cut_end": last_ok, "empty_frames": fallback_ratio <= MAX_EMPTY,
              "subtitle_overflow": not overflows, "loudness": -16.0 <= lufs <= -12.0, "format": fmt_ok}
    score = max(0, 10 - sum(PENALTIES[k] for k, ok in checks.items() if not ok))
    report = {"checks": checks, "blocking": [k for k in BLOCKING if not checks[k]],
              "details": {"fallback_ratio": round(fallback_ratio, 3), "overflows": overflows, "lufs": lufs}}
    return score, report


def _db(seg: np.ndarray) -> float:
    return 10 * math.log10(float(np.mean(seg ** 2)) + 1e-12) if len(seg) else -120.0


def cut_levels(source: Path, start: float, end: float) -> tuple[float, float, float, float]:
    """(énergie à la coupe de début, à la coupe de fin, niveau de parole, bruit de fond) en dB, sur le son source :
    le rendu a des fondus d'entrée et de sortie qui rendent ses bords silencieux."""
    half = WINDOW_S / 2
    t0 = max(0.0, start - half)
    audio = read_audio(source, t0, end + half, sr=SR)

    def window(t: float) -> np.ndarray:
        c = int(round((t - t0) * SR))
        return audio[max(0, c - int(half * SR)):c + int(half * SR)]

    step = int(WINDOW_S * SR)
    body = audio[int(round((start - t0) * SR)):int(round((end - t0) * SR))]
    levels = [_db(body[i:i + step]) for i in range(0, max(1, len(body) - step + 1), step)]
    return (_db(window(start)), _db(window(end)), float(np.percentile(levels, SPEECH_PCTL)),
            float(np.percentile(levels, NOISE_PCTL)))


def cut_ok(edge_db: float, speech_db: float, noise_db: float) -> bool:
    floor_limit = min(noise_db + NOISE_MARGIN_DB, speech_db - FLOOR_CAP_DB)
    return speech_db < SILENT_CLIP_DB or edge_db <= max(speech_db - CUT_SILENCE_DB, floor_limit)


def _whisper_hear(audio: np.ndarray, language: str | None, model: str | None = None) -> list[str]:
    from clipfactory.pipeline.transcribe import whisper_model
    segments, _ = whisper_model(model or get_settings().whisper_model).transcribe(audio, language=language,
                                                                                 word_timestamps=True)
    return [w.word for seg in segments for w in seg.words or []]


def build_inputs(s: Session, task: Task) -> dict:
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    montage, _ = get_montage(s, clip.id)
    try:
        check_analysed(clip, montage)
    except NeedsAnalysis as e:
        raise PermanentError("bornes non analysées : relancer l'analyse") from e
    # sans montage : modèle du profil ; avec : modèle, mots et titre effectifs du montage
    ctx = context_for(s, clip, None, montage)
    tpl_row = s.scalar(select(Template).where(Template.name == ctx.template_name))
    render_row = s.scalar(select(Render).where(Render.clip_id == clip.id, Render.template_id == tpl_row.id))
    if render_row is None:
        raise PermanentError("aucun rendu du modèle du clip à contrôler")
    return {"ctx": ctx.model_dump(mode="json"), "render_path": render_row.path, "language": video.language,
            "fps_str": video.fps_str, "whisper_model": get_settings().whisper_model,
            "gaming": video.kind == "gaming"}


def compute(inputs: dict, ws: Workspace, hear: Hear | None = None) -> dict:
    model = inputs["whisper_model"]
    hear = hear or (lambda audio, language: _whisper_hear(audio, language, model))
    ctx = PrepareContext.model_validate(inputs["ctx"])
    try:
        inp = prepare_from(ctx)
    except NeedsAnalysis as e:
        raise PermanentError("bornes non analysées : relancer l'analyse") from e
    montage = inp.montage
    start, end = (montage.trim.start, montage.trim.end) if montage else (ctx.start_s, ctx.end_s)
    try:
        out = ws.fetch(inputs["render_path"])
    except blobstore.StorageNotFound as e:
        raise PermanentError("fichier du rendu introuvable dans le stockage") from e
    info = probe(out)
    expected = words_between(read_transcript(ctx.video_id)["words"], start, end)
    heard_start, heard_end, words_match = [], [], {}
    first_ok = last_ok = True  # sans mots attendus, les bornes sont sans objet (no_words bloque)
    levels = {}
    if expected:
        source = ws.fetch(source_key(ctx.video_id))
        edge_start, edge_end, speech, noise = cut_levels(source, start, end)
        # Début ou fin de la source : pas une coupe (rien avant, rien après), même si la source y est coupée en plein son.
        first_ok = start < WINDOW_S or cut_ok(edge_start, speech, noise)
        last_ok = end > probe(source).duration - WINDOW_S or cut_ok(edge_end, speech, noise)
        levels = {"edge_db_start": round(edge_start, 1), "edge_db_end": round(edge_end, 1),
                  "speech_db": round(speech, 1), "noise_floor_db": round(noise, 1)}
        # Retranscription de 3 s sans contexte : Whisper se trompe souvent (« monstre » pour « monstrueux ») ;
        # gardée pour information, elle ne décide plus des coupes.
        heard_start = hear(read_audio(out, 0, EDGE_S), inputs["language"])[:3]
        heard_end = hear(read_audio(out, max(0.0, info.duration - EDGE_S), None), inputs["language"])[-3:]
        words_match = {"words_match_start": boundary_ok(expected[0]["w"], heard_start),
                       "words_match_end": boundary_ok(expected[-1]["w"], heard_end)}
    fmt_ok = (info.width, info.height) == (1080, 1920) and info.fps_str == inputs["fps_str"]
    shown = inp.words if montage else expected  # sous-titres affichés (mots corrigés dans l'éditeur)
    score, report = evaluate(first_ok, last_ok, inp.plan.fallback_ratio(),
                             overflowing_groups(shown, inp.tpl, title=inp.title), loudness(out), fmt_ok,
                             has_words=bool(expected))
    report["details"].update(levels, heard_start=heard_start, heard_end=heard_end, **words_match)
    sheet = ws.path("qa.png")
    contact_sheet(out, sheet)
    ws.publish(sheet, qa_key(ctx.video_id, ctx.clip_id), "image/png")
    if montage is not None:  # clip monté : l'utilisateur a choisi ses bornes, on signale sans rejeter
        report["warnings"], report["blocking"] = report["blocking"], []
    else:
        # gaming : une action jouée sans un mot (doublé, triplé) est un vrai clip, signalé sans être rejeté
        hard = tuple(k for k in HARD_BLOCKING if not (k == "no_words" and inputs.get("gaming")))
        soft = [k for k in report["blocking"] if k not in hard]
        if soft:
            report["warnings"] = soft
            report["blocking"] = [k for k in report["blocking"] if k in hard]
    if inp.tpl.layout == "camsplit":
        # webcam introuvable : rendu avec la mise en page automatique, signalé sans rejeter le clip
        report["details"]["layout"] = "camsplit" if inp.cam is not None else "auto"
        report["details"]["cam_box"] = ctx.cam_box    # None : pas cherchée, [] : pas de webcam
        if inp.cam is None:
            report.setdefault("warnings", []).append("no_webcam")
    state = ClipState.AUTO_REJECTED if report["blocking"] else ClipState.TO_REVIEW
    return {"qa_score": score, "qa_report": report, "state": state.value}


def apply_result(s: Session, task: Task, result: dict) -> None:
    clip = s.get(Clip, task.clip_id)
    clip.qa_score, clip.qa_report, clip.state = result["qa_score"], result["qa_report"], ClipState(result["state"])
    from clipfactory import feedback
    owner = clip.video.owner_id
    # pilotage : clip livré, une seule fois (une retouche rendue repasse par la QA)
    if (clip.state == ClipState.TO_REVIEW and owner is not None
            and not feedback.recent(s, "clip_ready", owner, clip.id, feedback.RETENTION)):
        feedback.record(s, "clip_ready", user_id=clip.video.owner_id, video_id=clip.video_id, clip_id=clip.id,
                        moment_id=clip.moment_id, algo=feedback.algo_version(),
                        data={"start_s": clip.start_s, "end_s": clip.end_s,
                              "duration_s": round(clip.end_s - clip.start_s, 2), "qa_score": clip.qa_score,
                              "passage": clip.video.passage})


def qa(s: Session, task: Task, hear: Hear | None = None) -> None:
    run_local(s, task, build_inputs, compute, apply_result, hear=hear)
