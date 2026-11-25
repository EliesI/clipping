"""Signal du son : piste audio seule (jamais la vidéo), intensité sonore par seconde (ffmpeg ebur128), pics au-dessus
du niveau habituel du streamer (médiane glissante, silences exclus)."""
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin

import httpx
import numpy as np
import yt_dlp

from clipfactory import progress, twitch_auth, youtube_auth
from clipfactory.errors import PermanentError
from clipfactory.moments.config import AudioCfg
from clipfactory.moments.peaks import AUDIO, Peak, rolling_median, runs

M_LINE = re.compile(r"t:\s*([\d.]+)\s+TARGET.*?M:\s*(-?[\d.]+)")


MAP_URI = re.compile(r'#EXT-X-MAP:.*?URI="([^"]+)"')


def hls_parts(playlist: str, base_url: str) -> tuple[list[str], bool]:
    """Morceaux à mettre bout à bout, dans l'ordre. Playlist fMP4 (rediffs Twitch récentes) : le segment
    d'initialisation (`#EXT-X-MAP`) passe avant ses morceaux, sinon le fichier est illisible ; True si fMP4."""
    parts, init, fmp4 = [], None, False
    for raw in playlist.splitlines():
        line = raw.strip()
        if m := MAP_URI.match(line):
            fmp4, init = True, urljoin(base_url, m.group(1))
            parts.append(init)               # nouvel en-tête (une discontinuité peut en changer)
        elif line and not line.startswith("#"):
            parts.append(urljoin(base_url, line))
    return parts, fmp4


def download_hls(playlist_url: str, dest: Path, http: httpx.Client | None = None, workers: int = 16) -> Path:
    """Télécharge une playlist HLS de VOD morceau par morceau en parallèle et les met bout à bout (TS concaténable, ou
    fMP4 précédé de son segment d'initialisation : le fichier prend alors l'extension .mp4).
    yt-dlp traite les VOD Twitch (`PLAYLIST-TYPE:EVENT`) comme des directs et les lit en temps réel."""
    http = http or httpx.Client(timeout=30, follow_redirects=True)
    text = http.get(playlist_url).raise_for_status().text
    urls, fmp4 = hls_parts(text, playlist_url)
    if fmp4:
        dest = dest.with_suffix(".mp4")
    return fetch_parts(urls, dest, http, workers)


def hls_section(playlist: str, base_url: str, start: float, end: float) -> tuple[list[str], float, bool]:
    """Morceaux qui couvrent [start, end] (segment d'initialisation fMP4 en tête, comme `hls_parts`), instant où
    commence le premier, et True si fMP4."""
    parts, init, written, t, t0, length = [], None, None, 0.0, None, 0.0
    for raw in playlist.splitlines():
        line = raw.strip()
        if m := MAP_URI.match(line):
            init = urljoin(base_url, m.group(1))
        elif line.startswith("#EXTINF:"):
            length = float(line[8:].split(",")[0])
        elif line and not line.startswith("#"):
            if t + length > start and t < end:
                if init and init != written:
                    parts.append(init)
                    written = init
                parts.append(urljoin(base_url, line))
                t0 = t if t0 is None else t0
            t += length
    return parts, t0 or 0.0, init is not None


def sub_playlist(playlist: str, base_url: str, start: float, end: float) -> tuple[str, float]:
    """Playlist HLS réduite aux morceaux qui couvrent [start, end] (adresses absolues, segment d'initialisation fMP4
    compris) et instant où commence le premier : lue depuis son début, sans saut (ffmpeg ne sait pas sauter dans une
    rediff Twitch fMP4)."""
    head, body, init, written, t, t0, length, extinf = [], [], None, None, 0.0, None, 0.0, ""
    for raw in playlist.splitlines():
        line = raw.strip()
        if m := MAP_URI.match(line):
            init = urljoin(base_url, m.group(1))
        elif line.startswith("#EXTINF:"):
            length, extinf = float(line[8:].split(",")[0]), line
        elif line.startswith(("#EXT-X-TARGETDURATION", "#EXT-X-VERSION")):
            head.append(line)
        elif line and not line.startswith("#"):
            if t + length > start and t < end:
                if init and init != written:
                    body += (["#EXT-X-DISCONTINUITY"] if body else []) + [f'#EXT-X-MAP:URI="{init}"']
                    written = init
                body += [extinf, urljoin(base_url, line)]
                t0 = t if t0 is None else t0
            t += length
    text = "\n".join(["#EXTM3U", *head, "#EXT-X-PLAYLIST-TYPE:VOD", *body, "#EXT-X-ENDLIST", ""])
    return text, t0 or 0.0


def fetch_parts(urls: list[str], dest: Path, http: httpx.Client, workers: int = 16) -> Path:
    """Morceaux téléchargés en parallèle et mis bout à bout dans l'ordre."""
    def fetch(url: str) -> bytes:
        for attempt in range(3):
            try:
                return http.get(url).raise_for_status().content
            except httpx.HTTPError:
                if attempt == 2:
                    raise
        raise AssertionError

    tmp = dest.with_suffix(dest.suffix + ".part")
    with ThreadPoolExecutor(workers) as pool, tmp.open("wb") as f:
        for i, chunk in enumerate(pool.map(fetch, urls), start=1):   # map garde l'ordre des morceaux
            f.write(chunk)
            progress.report("audio", 100 * i / len(urls))
    tmp.rename(dest)
    return dest


def download_audio(url: str, dest: Path, window: tuple[float, float] | None = None) -> Path:
    """Piste audio seule : Twitch → playlist « Audio_Only » téléchargée en parallèle ; ailleurs → yt-dlp.
    `window=(début, fin)` : seule cette plage est téléchargée, rendue en `dest` (AAC mono, temps relatifs au début)."""
    if "twitch.tv" in url:
        opts = {"quiet": True, "format": "Audio_Only/audio_only/worst",
                **twitch_auth.ydl_opts(url, allowed=twitch_auth.active())}
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        if window is None:
            return download_hls(info["url"], dest.with_suffix(".ts"))
        http = httpx.Client(timeout=30, follow_redirects=True)
        urls, t0, fmp4 = hls_section(http.get(info["url"]).raise_for_status().text, info["url"], *window)
        if not urls:
            raise PermanentError("plage hors de la rediff")
        raw = fetch_parts(urls, dest.with_name(f"{dest.stem}-raw{'.mp4' if fmp4 else '.ts'}"), http)
        return _section_audio(raw, dest, window[0] - t0, window[1] - window[0])
    opts = {"format": "bestaudio[vcodec=none]/worst", "quiet": True, "noprogress": True, **youtube_auth.ydl_opts(url)}
    if window is None:
        opts["outtmpl"] = str(dest.with_suffix(".%(ext)s"))
    else:       # plage seule (comme kills.download_video)
        opts["outtmpl"] = str(dest.with_name(f"{dest.stem}-raw.%(ext)s"))
        opts["download_ranges"] = yt_dlp.utils.download_range_func(None, [window])
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        got = Path(ydl.prepare_filename(info))
    return got if window is None else _section_audio(got, dest, 0.0, window[1] - window[0])


def _section_audio(raw: Path, dest: Path, start: float, length: float) -> Path:
    """Plage téléchargée → `dest` (AAC mono) coupée à [start, start + length] ; le fichier brut est supprimé."""
    try:
        cmd = ["ffmpeg", "-v", "error", "-y"] + (["-ss", f"{start:.3f}"] if start > 0 else [])
        subprocess.run([*cmd, "-t", f"{length:.3f}", "-i", str(raw), "-vn", "-ac", "1", "-c:a", "aac", "-b:a", "96k",
                        str(dest)], check=True)
    finally:
        raw.unlink(missing_ok=True)
    return dest


def extract_audio(src: Path, dest: Path) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-c:a", "aac", "-b:a", "96k",
                    str(dest)], check=True)
    return dest


def parse_ebur128(stderr: str) -> list[float]:
    """Moyenne énergétique des mesures « M » (toutes les 100 ms) par seconde entière."""
    buckets: dict[int, list[float]] = {}
    for t, m in M_LINE.findall(stderr):
        buckets.setdefault(int(float(t)), []).append(float(m))
    if not buckets:
        return []
    out = []
    for sec in range(max(buckets) + 1):
        vals = buckets.get(sec)
        out.append(10 * np.log10(np.mean([10 ** (v / 10) for v in vals])) if vals else -70.0)
    return [round(float(v), 2) for v in out]


def loudness(path: Path) -> list[float]:
    done = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "ebur128",
                           "-f", "null", "-"], capture_output=True, text=True, check=True)
    return parse_ebur128(done.stderr)


def audio_peaks(lufs: list[float], cfg: AudioCfg) -> list[Peak]:
    x = np.asarray(lufs, dtype=float)
    if len(x) == 0:
        return []
    voiced = x > cfg.floor_lufs
    if not voiced.any():
        return []
    # niveau habituel calculé sans les silences : un silence remplacé par le niveau médian du stream
    filled = np.where(voiced, x, np.median(x[voiced]))
    normal = rolling_median(filled, cfg.baseline_s)
    excess = np.where(voiced, x - normal, 0.0)
    peaks = []
    for a, b in runs(excess >= cfg.min_lu):
        if b - a < cfg.min_len_s:
            continue
        i = a + int(np.argmax(excess[a:b]))
        peaks.append(Peak(float(i), min(1.0, excess[i] / (cfg.min_lu * 2)), AUDIO, f"son +{excess[i]:.0f} LU"))
    return peaks


SPOKEN_BEFORE_S, SPOKEN_AFTER_S = 2.0, 3.0     # parole autour du pic : le cri commence avant, la phrase suit


def spoken_peaks(peaks: list[Peak], words: list[dict], before_s: float = SPOKEN_BEFORE_S,
                 after_s: float = SPOKEN_AFTER_S) -> list[Peak]:
    """Pics de son gardés seulement si quelqu'un parle autour (mot transcrit dans [t − before_s, t + after_s]) : le son
    d'un jeu (explosion, musique, cinématique) monte sans que le streamer réagisse, ce n'est pas un signal."""
    spans = sorted((float(w["s"]), float(w["e"])) for w in words)
    starts = np.asarray([s for s, _ in spans])
    ends = np.maximum.accumulate(np.asarray([e for _, e in spans])) if spans else np.asarray([])
    out = []
    for p in peaks:
        lo, hi = p.t - before_s, p.t + after_s
        i = int(np.searchsorted(starts, hi, side="right"))     # mots commencés avant la fin de la fenêtre
        if i and ends[i - 1] >= lo:                              # l'un d'eux finit après son début
            out.append(p)
    return out
