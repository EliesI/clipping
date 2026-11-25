"""Détection de bout en bout pour une source (rediff Twitch, lien, fichier) avec un cache disque par source : signaux,
fusion, propositions. Aucune base, aucun compte (E1)."""
import json
import re
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from clipfactory import progress
from clipfactory.brain.base import Brain
from clipfactory.brain.prompts import load_prompt
from clipfactory.costs import brain_eur, load_costs
from clipfactory.moments import audio as audio_sig
from clipfactory.moments.chat import ChatCounts, chat_peaks, fetch_chat
from clipfactory.moments.config import MomentsConfig
from clipfactory.moments.fuse import fuse
from clipfactory.moments import kills as kill_sig
from clipfactory.moments.peaks import CHAT, COMMUNITY, GAME, Peak
from clipfactory.moments.propose import Proposal, ask_opus, combine
from clipfactory.moments.twitch_api import (ClipGroup, ClipInfo, TwitchApi, TwitchUnavailable, community_peaks,
                                            group_clips)
from clipfactory.moments.voice import voice_peaks
from clipfactory.pipeline.select import MomentOut
from clipfactory.settings import get_settings

TWITCH_VOD = re.compile(r"twitch\.tv/videos/(\d+)")


@dataclass(frozen=True)
class Source:
    kind: Literal["twitch_vod", "url", "file"]
    ref: str

    @property
    def url(self) -> str:
        return f"https://www.twitch.tv/videos/{self.ref}" if self.kind == "twitch_vod" else self.ref


@dataclass
class Detection:
    duration_s: float
    proposals: list[Proposal]
    community: list[ClipGroup] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    brain_eur: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    # vidéo gaming : jeu reconnu, joueur, statut (ok, unknown_game, no_player, error) et catégorie Twitch
    kills: dict | None = None


def parse_source(arg: str) -> Source:
    if m := TWITCH_VOD.search(arg):
        return Source("twitch_vod", m.group(1))
    if re.match(r"https?://", arg):
        return Source("url", arg)
    return Source("file", arg)


def _cached(path: Path, compute: Callable[[], object]):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    value = compute()
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return value


def transcribe_file(audio: Path) -> dict:
    """Whisper sur un fichier audio (GPU) ; même format que transcript.json du pipeline."""
    from clipfactory.media import read_audio
    from clipfactory.pipeline.transcribe import whisper_model
    from clipfactory.pipeline.words import merge_fragments
    segments, info = whisper_model(get_settings().whisper_model).transcribe(
        read_audio(audio), language=None, word_timestamps=True, beam_size=5,
        vad_filter=True, vad_parameters={"min_silence_duration_ms": 300})
    segs, raw = [], []
    for seg in segments:
        segs.append({"start": seg.start, "end": seg.end, "text": seg.text.strip()})
        raw += [{"w": w.word, "s": w.start, "e": w.end, "p": round(w.probability, 3)} for w in seg.words or []]
        progress.report("transcript", 100 * seg.end / max(info.duration, 1))
    return {"language": info.language, "duration": info.duration, "segments": segs, "words": merge_fragments(raw)}


def _audio_file(source: Source, cache: Path) -> Path:
    found = sorted(f for f in cache.glob("audio.*") if not f.name.endswith(".part"))   # téléchargement interrompu
    if found:
        return found[0]
    if source.kind == "file":
        return audio_sig.extract_audio(Path(source.ref), cache / "audio.m4a")
    return audio_sig.download_audio(source.url, cache / "audio")


def _kills(source: Source, cache: Path, window: tuple[float, float] | None, title: str | None,
           duration: float) -> dict:
    """Kills du joueur lus à l'écran (vidéo gaming d'un jeu réglé dans config/games.yaml) ; la vidéo téléchargée pour
    l'occasion est supprimée ensuite. Jamais bloquant : un échec est noté dans les signaux absents."""
    games = kill_sig.load_games(get_settings().config_dir)
    category = kill_sig.twitch_game(source.ref) if source.kind == "twitch_vod" else None
    try:
        if source.kind == "file":
            path, start, length = Path(source.ref), (window[0] if window else 0.0), duration
        elif source.kind == "twitch_vod":             # flux lu directement, sans téléchargement
            path, start, length = kill_sig.twitch_stream(source.url), (window[0] if window else 0.0), duration
        else:                                         # YouTube : adresse liée au proxy, téléchargement nécessaire
            path = kill_sig.download_video(source.url, cache / "video", window)
            start, length = 0.0, duration
        game = kill_sig.detect_game(title, path, games, duration, category)
        if game is None:
            return {"peaks": [], "status": "unknown_game", "category": category, "missing": "kills : jeu non reconnu"}
        if source.kind == "twitch_vod" and games[game].height > kill_sig.HEIGHT:   # HUD trop petit en 720p
            path = kill_sig.twitch_stream(source.url, games[game].height)
        rows = kill_sig.read_video_parallel(path, games[game], start, length,
                                   on_progress=lambda pct: progress.report("kills", pct))
        lines: list = []
        player, peaks = kill_sig.events(rows, games[game], lines)
        if player is None:
            return {"game": game, "status": "no_player", "category": category, "peaks": [],
                    "missing": f"kills : joueur non reconnu ({games[game].name})"}
        return {"game": game, "player": player, "status": "ok", "category": category,
                "peaks": [asdict(p) for p in peaks], "lines": lines}
    except Exception as e:   # noqa: BLE001 — un signal en panne ne bloque pas la recherche
        return {"peaks": [], "status": "error", "category": category,
                "missing": f"kills indisponibles : {type(e).__name__}"}
    finally:                 # vidéo téléchargée, ou restes d'un téléchargement interrompu
        for leftover in cache.glob("video.*"):
            leftover.unlink(missing_ok=True)


def detect(source: Source, cache: Path, cfg: MomentsConfig, *, blind: bool = False, use_ai: bool = True,
           brain: Brain | None = None, transcribe_fn: Callable[[Path], dict] | None = None,
           twitch: TwitchApi | None = None, signals_to_opus: bool = True,
           window: tuple[float, float] | None = None, kind: str | None = None,
           title: str | None = None, section: bool = False) -> Detection:
    """`signals_to_opus=False` : référence « Opus seul » du banc (texte sans marqueurs, sans candidats).
    `kind` : type de vidéo (scoring.KINDS), qui règle les consignes d'Opus et la notation ; vidéo gaming : kills lus à
    l'écran (`title` aide à reconnaître le jeu).
    `window=(début, fin)` en secondes : seule cette tranche est analysée (banc court) ; les temps rendus sont relatifs
    au début de la tranche. `section=True` (tranche d'une rediffusion de l'agent) : seuls l'audio et le chat de la
    tranche sont téléchargés, au lieu de toute la source."""
    cache.mkdir(parents=True, exist_ok=True)
    sfx = f"-{int(window[0])}-{int(window[1])}" if window else ""
    part_only = bool(section and window and source.kind != "file")
    settings = get_settings()
    missing: list[str] = []
    peaks: list[Peak] = []
    groups: list[ClipGroup] = []
    info: dict = {}
    if source.kind == "twitch_vod":
        progress.report("viewer_clips", 0)
        try:
            api = twitch or TwitchApi(settings.twitch_client_id, settings.twitch_client_secret)
            vod = None

            def _info() -> dict:
                nonlocal vod
                vod = api.video(source.ref)
                return {"duration_s": vod.duration_s, "title": vod.title, "login": vod.login,
                        "created_at": vod.created_at.isoformat()}
            info = _cached(cache / "info.json", _info)

            def _clips() -> list:
                return [asdict(c) for c in api.clips(vod or api.video(source.ref))]
            groups = group_clips([ClipInfo(**c) for c in _cached(cache / "clips.json", _clips)], cfg.fuse.gap_s)
            peaks += community_peaks(groups)
        except TwitchUnavailable as e:
            missing.append(f"clips des spectateurs indisponibles : {e}")
        except Exception as e:   # noqa: BLE001 — un signal en panne ne bloque pas la détection ; jamais le texte brut
            # (une erreur HTTP contient l'URL de la requête)
            status = getattr(getattr(e, "response", None), "status_code", None)
            missing.append(f"clips des spectateurs indisponibles : {type(e).__name__}"
                           + (f" (HTTP {status})" if status else ""))
        progress.report("chat", 0)
        chat_path = cache / (f"chat{sfx}.json" if part_only else "chat.json")
        absent = cache / "chat-absent.txt"
        if not chat_path.exists() and not absent.exists():
            if part_only:       # chat de la tranche seule, compteurs relatifs à son début
                counts, why = fetch_chat(source.ref, window[1], cfg.chat, start=window[0])
            else:
                counts, why = fetch_chat(source.ref, float(info.get("duration_s", 0) or 0), cfg.chat)
            if counts is None and why.startswith("chat temporairement"):
                missing.append(why)                     # panne passagère : pas mise en cache, retentée au prochain passage
            elif counts is None:
                absent.write_text(why, encoding="utf-8")
            else:
                chat_path.write_text(json.dumps(asdict(counts)), encoding="utf-8")
        if chat_path.exists():
            shift = window[0] if part_only else 0.0
            peaks += [Peak(p.t + shift, p.strength, p.kind, p.detail) for p in
                      chat_peaks(ChatCounts(**json.loads(chat_path.read_text(encoding="utf-8"))), cfg.chat)]
        elif absent.exists():
            missing.append(absent.read_text(encoding="utf-8") or "chat indisponible")
    else:
        missing += ["clips des spectateurs : source hors Twitch", "chat : source hors Twitch"]

    def audio_path() -> Path:
        part = cache / f"audio{sfx}.m4a"
        if part_only:           # plage seule téléchargée
            return part if part.exists() else audio_sig.download_audio(source.url, part, window)
        full = _audio_file(source, cache)
        if not window:
            return full
        if not part.exists():
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(window[0]), "-t", str(window[1] - window[0]),
                            "-i", str(full), "-vn", "-ac", "1", "-c:a", "aac", "-b:a", "96k", str(part)], check=True)
        return part

    if window:
        a, b = window
        peaks = [Peak(p.t - a, p.strength, p.kind, p.detail) for p in peaks if a <= p.t < b]
        groups = [ClipGroup(g.t - a, g.count, g.views, g.titles) for g in groups if a <= g.t < b]
    progress.report("audio", 0)
    lufs = _cached(cache / f"lufs{sfx}.json", lambda: audio_sig.loudness(audio_path()))
    if not (cache / "info.json").exists():
        (cache / "info.json").write_text(json.dumps({"duration_s": float(len(lufs))}), encoding="utf-8")
    duration = float(window[1] - window[0]) if window else float(info.get("duration_s") or len(lufs))
    loud = audio_sig.audio_peaks(lufs, cfg.audio)

    progress.report("transcript", 0)
    transcript = _cached(cache / f"transcript{sfx}.json", lambda: (transcribe_fn or transcribe_file)(audio_path()))
    peaks += audio_sig.spoken_peaks(loud, transcript["words"])     # son fort sans parole : le jeu, pas une réaction
    peaks += voice_peaks(transcript["words"], cfg.voice)
    kills = None
    if kind == "gaming":
        progress.report("kills", 0)
        found = _cached(cache / f"kills{sfx}.json", lambda: _kills(source, cache, window, title, duration))
        peaks += [Peak(**p) for p in found["peaks"]]
        kills = {k: found.get(k) for k in ("game", "player", "status", "category")}
        kills["found"] = [[round(p["t"], 1), p["detail"]] for p in found["peaks"]]   # tous les kills lus, temps de la plage
        kills["lines"] = found.get("lines") or []                                      # texte lu de chaque kill compté
        if found.get("missing"):
            missing.append(found["missing"])

    candidates = fuse(peaks, cfg.fuse, blind=blind, duration_s=duration) if signals_to_opus else []
    moments: list[MomentOut] = []
    tin = tout = 0
    if use_ai:
        progress.report("brain", 0)
        _, version = load_prompt("propose")
        key = (("aveugle" if blind else "complet") if signals_to_opus else "texte") + (f"-{kind}" if kind else "") \
            + (f"-{settings.brain_effort_propose}" if settings.brain_effort_propose else "") \
            + ("-compact" if settings.propose_compact_transcript else "")
        opus_path = cache / f"opus-{version.replace('/', '-')}-{key}{sfx}.json"
        if opus_path.exists():
            saved = json.loads(opus_path.read_text(encoding="utf-8"))
        else:
            from clipfactory.brain.factory import get_brain
            found, tin, tout = ask_opus(transcript["segments"], candidates, brain or get_brain(settings, "propose"),
                                        transcript["language"], cfg.propose, kind=kind,
                                        compact=settings.propose_compact_transcript)
            saved = {"moments": [mo.model_dump() for mo in found], "input_tokens": tin, "output_tokens": tout}
            opus_path.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        moments = [MomentOut.model_validate(mo) for mo in saved["moments"]]
        tin, tout = saved["input_tokens"], saved["output_tokens"]
    cost = brain_eur(load_costs(settings.config_dir), settings.brain_model, tin, tout) if use_ai else 0.0
    chat = any(p.kind in (CHAT, COMMUNITY, GAME) for p in peaks)
    return Detection(duration, combine(moments, candidates, cfg.propose, duration, chat=chat, kind=kind), groups, missing, cost,
                     tin, tout, kills)
