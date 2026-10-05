"""Graphe audio du rendu : voix normalisée, effets de l'accroche, musiques (baisse automatique sous la voix),
son du B-roll ; limiteur final. Entrée 0 : image (pipe) ; entrée 1 : source ; puis effets et calques."""
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass
class AudioLayer:
    path: Path
    start: float     # s, relatif au début du clip
    end: float
    offset: float    # départ dans le fichier
    volume: float
    duck: bool       # baisse automatique quand la voix parle (musique)


JOIN_FADE_S = 0.012     # fondu de part et d'autre d'une coupe : pas de clic à la jonction


def keep_chain(keep: Sequence[tuple[float, float]]) -> tuple[str, str]:
    """Son de la source sans les passages coupés : (filtres à ajouter au graphe, étiquette du son obtenu).
    `keep` : intervalles gardés en secondes depuis le début de l'entrée source."""
    if not keep:
        return "", "[1:a]"
    n = len(keep)
    parts = [f"[1:a]asplit={n}" + "".join(f"[s{i}]" for i in range(n)) if n > 1 else "[1:a]anull[s0]"]
    for i, (a, b) in enumerate(keep):
        f = min(JOIN_FADE_S, (b - a) / 3)
        parts.append(f"[s{i}]atrim=start={a:.4f}:end={b:.4f},asetpts=PTS-STARTPTS,"
                     f"afade=t=in:d={f:.4f},afade=t=out:st={max(0.0, b - a - f):.4f}:d={f:.4f}[k{i}]")
    parts.append("".join(f"[k{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[src]")
    return ";".join(parts) + ";", "[src]"


def audio_graph(dur: float, voice_volume: float, has_sfx: bool, layers: Sequence[AudioLayer],
                keep: Sequence[tuple[float, float]] = ()) -> tuple[list[str], str]:
    """`keep` : passages gardés de la source (secondes depuis son début) quand le clip a des passages coupés."""
    fades = f"afade=t=in:d=0.05,afade=t=out:st={max(dur - 0.15, 0):.2f}:d=0.15"
    pre, src = keep_chain(keep)
    if not has_sfx and not layers and voice_volume == 1:
        # chemin automatique : exactement la chaîne d'avant l'éditeur (loudnorm garantit déjà la crête)
        return [], f"{pre}{src}loudnorm=I=-14:TP=-1.5:LRA=11,{fades},aresample=48000[a]"
    # limiteur sans remontée automatique du niveau (alimiter level=1 remonterait tout de 1/0,89, +1 dB)
    limiter = "alimiter=limit=0.89:level=disabled"
    inputs: list[str] = []
    parts: list[str] = []
    ducked = [i for i, layer in enumerate(layers) if layer.duck]
    voice = f"{pre}{src}loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000" + (f",volume={voice_volume:g}" if voice_volume != 1 else "")
    if ducked:
        voice += f",asplit={len(ducked) + 1}[voice]" + "".join(f"[key{i}]" for i in ducked)
    else:
        voice += "[voice]"
    parts.append(voice)
    mix = ["[voice]"]
    nxt = 2
    if has_sfx:
        parts.append(f"[{nxt}:a]aresample=48000[fx]")
        mix.append("[fx]")
        nxt += 1
    for i, layer in enumerate(layers):
        inputs += ["-i", str(layer.path)]
        length = layer.end - layer.start
        delay = int(round(layer.start * 1000))
        chain = (f"[{nxt}:a]atrim=start={layer.offset:.3f}:duration={length:.3f},asetpts=PTS-STARTPTS,"
                 f"aresample=48000,volume={layer.volume:g},adelay=delays={delay}:all=1,apad=whole_dur={dur:.3f}")
        if layer.duck:
            parts.append(chain + f"[raw{i}]")
            parts.append(f"[raw{i}][key{i}]sidechaincompress=threshold=0.02:ratio=8:attack=20:release=400[l{i}]")
        else:
            parts.append(chain + f"[l{i}]")
        mix.append(f"[l{i}]")
        nxt += 1
    if len(mix) == 1:
        parts.append(f"[voice]{limiter},{fades}[a]")
    else:
        parts.append("".join(mix) + f"amix=inputs={len(mix)}:duration=first:normalize=0,{limiter},{fades}[a]")
    return inputs, ";".join(parts)
