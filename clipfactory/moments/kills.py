"""Signal « kills » des vidéos gaming : le jeu affiche les éliminations (fil « tueur → victime », compteur de kills du
joueur, journal écrit) ; on les lit à l'écran (OCR) sur une image toutes les 2 secondes en 720p, on reconnaît le
joueur, et ses kills deviennent des pics : un kill seul, ou une série (doublé, triplé…) qui fait souvent le clip même
sans un mot du streamer.

Réglages par jeu dans config/games.yaml (zones en fractions de l'image). Le joueur est reconnu sans rien demander :
le tueur dont les kills font monter son compteur, ou le pseudo affiché dans son HUD (vote sur toute la vidéo).
Essai du 2026-10-07 : H1Z1, Delta Force et League of Legends lus en 1080p comme en 720p."""
import logging
import os
import re
import subprocess
import unicodedata
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, as_completed
from difflib import SequenceMatcher
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

import numpy as np
import yaml
from pydantic import BaseModel

from clipfactory.moments.peaks import GAME, Peak

log = logging.getLogger(__name__)

EVERY_S = 2.0                 # une image toutes les 2 s : une ligne du fil reste affichée 5 à 6 s
HEIGHT = 720                  # 720p suffit (essai) et se télécharge plus vite
SAME = 0.7                    # deux pseudos lus sont le même joueur à partir de cette ressemblance
SERIES_GAP_S = 15.0           # deux kills à moins de 15 s font partie de la même série
DEDUP_S = 12.0                # une même ligne du fil reste affichée plusieurs images
UNCHANGED = 3.0               # zone quasi identique à l'image précédente : pas relue (écart moyen des pixels)
SERIES_WORDS = {"doubl": 2, "tripl": 3, "quadr": 4, "penta": 5}
SERIES_NAMES = {2: "doublé", 3: "triplé", 4: "quadruplé", 5: "pentakill"}

Box = tuple[float, float, float, float]
# texte lu, x (fraction de la largeur de la zone), y (pixels, en 720p), part de l'insigne d'équipe autour du texte (0–1)
Item = tuple[str, float, float, float]
TEAM_MARK = 0.02              # au-delà, le pseudo porte l'insigne de l'équipe du joueur (H1Z1 : jaune)


class HighlightCfg(BaseModel):
    """Surlignage des lignes du fil qui concernent le joueur (fond rouge de CS2, cadre jaune-vert de Valorant) :
    part de pixels de cette couleur autour du nom (teinte OpenCV 0–180, plage qui peut passer par 0)."""
    hue: tuple[int, int]
    s_min: int = 100
    v_min: int = 60
    v_max: int = 255
    pad_x: int = 10              # marge autour du texte, en pixels de la zone lue (portrait compris : 70)
    pad_y: int = 14
    min: float = 0.1             # au-delà, le nom est surligné
    # CS2 : écart (px en 1080p) entre le bord gauche du cadre de la ligne surlignée et le début du nom ; au-delà de
    # lead_max, un tueur et un « + » précèdent le nom : le joueur n'a fait que l'aide (même si l'OCR a raté
    # « aloezs + »). None : pas de contrôle (Valorant : le portrait précède toujours le nom).
    lead_max: int | None = None


class FeedCfg(BaseModel):
    box: Box
    killer_max_x: float
    victim_min_x: float
    ignore: str = ""            # textes du HUD pris dans la zone (« SCORE », « 2 KILLS »…), jamais des pseudos
    team_mark: bool = False     # le jeu marque les pseudos de l'équipe du joueur (insigne jaune) : seuls candidats
    solo: bool = False          # victime souvent illisible (Delta Force) : une ligne au nom du joueur suffit
    highlight: HighlightCfg | None = None   # lignes du joueur surlignées : le joueur est le nom qui y revient le plus
    ignore_victim: str = ""     # victimes jamais comptées (bots d'entraînement de CS2 : « BOT Larry »)
    names_only: bool = False    # textes sans lettre écartés (argent, points de vie d'un bandeau voisin : « $4450 »)


class CounterCfg(BaseModel):
    box: Box
    re: str
    own: bool = False            # compte toujours les kills du joueur (KDA de LoL) : chaque hausse est un de ses kills


class LogCfg(BaseModel):
    box: Box
    re: str


class GameCfg(BaseModel):
    name: str
    twitch: list[str] = []      # catégorie Twitch de la rediff
    ocr_side: int = 480         # agrandissement des zones avant lecture (petit texte : plus grand, plus lent)
    height: int = HEIGHT        # hauteur des images lues (HUD écrit trop petit pour le 720p : 1080)
    title: str
    signature_box: Box
    signature: str
    feed: FeedCfg | None = None
    counter: CounterCfg | None = None
    name_box: Box | None = None
    log: LogCfg | None = None
    pause_box: Box | None = None   # texte affiché quand les kills ne comptent pas (échauffement)…
    pause: str = ""                # motif d'une image sans kill à compter (menu ouvert par-dessus le jeu), cherché
                                   # dans `pause_box` et dans le fil
    warmup: str = ""               # échauffement (« Warmup ») : vu par moments, toute la période est écartée…
    resume: str = ""               # …jusqu'au début du vrai match (« Match starting »)
    timer_box: Box | None = None   # minuteur de manche…
    timer_max_s: int = 0           # …au-delà, ce n'est pas une manche (deathmatch : 10:00 à 30:00) : image ignorée
    series_gap_s: float = 15.0     # deux kills plus proches forment une série (jeux en manches : plus long)
    series_names: dict[int, str] = {}   # noms propres au jeu (5 kills : « ace »)


@lru_cache
def _load(path: str) -> dict[str, GameCfg]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return {k: GameCfg.model_validate(v) for k, v in (data.get("games") or {}).items()}


def load_games(config_dir: Path) -> dict[str, GameCfg]:
    path = config_dir / "games.yaml"
    return _load(str(path)) if path.exists() else {}


def norm(text: str) -> str:
    """Pseudo comparable : sans accents, minuscules, lettres et chiffres seulement."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", ascii_text.lower())


def same(a: str, b: str) -> bool:
    return bool(a) and bool(b) and SequenceMatcher(None, a, b).ratio() >= SAME


_FOLD = str.maketrans("l1i0e", "iiioa")         # confusions de l'OCR sur le petit texte du fil


def same_victim(a: str, b: str) -> bool:
    """Même victime relue quelques secondes plus tard : plus tolérant que same (« hideko »/« hldoko »,
    « ufelukem »/« Ufakukam », « roGerxz666 »/« roGertzGcs ») ; deux victimes proches dans le temps ont des pseudos
    bien distincts."""
    if not a or not b:
        return False
    fa, fb = a.translate(_FOLD), b.translate(_FOLD)
    return SequenceMatcher(None, fa, fb).ratio() >= 0.55 or (min(len(fa), len(fb)) >= 4 and fa[:4] == fb[:4])


# ---- lecture : ce que l'OCR voit, ramené à des événements (fonctions pures, testées sans OCR) ----

def _lines(items: list[Item], tol: float = 7.0) -> list[list[Item]]:
    """Textes regroupés en lignes (même hauteur à ±7 px en 720p), chacune triée de gauche à droite."""
    out: list[list[Item]] = []
    for it in sorted(items, key=lambda i: i[2]):
        if out and abs(out[-1][-1][2] - it[2]) <= tol:
            out[-1].append(it)
        else:
            out.append([it])
    return [sorted(line, key=lambda i: i[1]) for line in out]


def feed_kills(rows: list[dict], cfg: FeedCfg) -> list[tuple[float, str, str, bool]]:
    """Kills du fil, tous joueurs confondus : (instant, tueur, victime, tueur de l'équipe du joueur), une fois par ligne
    affichée."""
    seen: list[tuple[float, str, str, bool]] = []
    for row in rows:
        for line in _lines(row.get("feed") or []):
            if len(line) < 2:
                continue
            killer, victim = line[0], line[-1]
            k, v = norm(killer[0]), norm(victim[0])
            if killer[1] > cfg.killer_max_x or victim[1] < cfg.victim_min_x or not k or not v or same(k, v):
                continue
            if k.isdigit() or v.isdigit() or (cfg.ignore and re.search(cfg.ignore, f"{killer[0]} {victim[0]}", re.IGNORECASE)):
                continue
            if not any(same(v, v2) and same(k, k2) and row["t"] - t2 <= DEDUP_S for t2, k2, v2, _ in seen):
                seen.append((row["t"], k, v, cfg.team_mark and killer[3] >= TEAM_MARK))
    return seen


def log_kills(rows: list[dict], cfg: LogCfg) -> list[tuple[float, str, int]]:
    """Kills écrits dans le journal du jeu : (instant, tueur, taille de la série annoncée, 1 sans annonce)."""
    pattern, seen, out = re.compile(cfg.re, re.IGNORECASE), set(), []
    for row in rows:
        for text in row.get("log") or []:
            m = pattern.search(text)
            key = norm(text)[:40]
            if not m or key in seen:
                continue
            seen.add(key)
            word = (m.group(2) or "").lower() if m.lastindex and m.lastindex >= 2 else ""
            size = next((n for w, n in SERIES_WORDS.items() if word.startswith(w)), 1)
            killer = norm(re.sub(r"^\d{1,2}:\d{2}", "", m.group(1)))
            if killer:
                out.append((row["t"], killer, size))
    return out


def solo_kills(rows: list[dict], cfg: FeedCfg, player: str, log: list | None = None) -> list[float]:
    """Kills du joueur sans lire la victime : chaque ligne du fil à son nom qui apparaît (le nombre de lignes à son nom
    affichées augmente d'une image à la suivante) est un kill. Une ligne manquée sur une seule image (lecture ratée)
    ne compte pas deux fois."""
    ignore = re.compile(cfg.ignore_victim) if cfg.ignore_victim else None

    def mine(line: list[Item]) -> bool:
        k = norm(killer_of(line[0][0]))
        # victime écartée (bot d'entraînement) : n'importe quel texte après le tueur (« BOT » peut être lu à part)
        if ignore and any(ignore.search(item[0]) for item in line[1:]):
            return False
        # préfixe (texte collé lu d'un bloc) ou suffixe (pseudo précédé d'une équipe : « LEGEND | ScreaM ») seulement
        # pour un pseudo assez long : « Me » ne vaut pas « Metro »
        long = len(player) >= 4
        if cfg.highlight and cfg.highlight.lead_max and len(line[0]) > 4 and line[0][4] > cfg.highlight.lead_max:
            return False                         # la ligne continue à gauche du nom : il n'a fait que l'aide
        raw = killer_of(line[0][0])
        # suffixe : seulement derrière un séparateur ou un tag d'équipe en capitales (« LEGEND | ScreaM »), pas
        # derrière un autre pseudo lu d'un bloc avec l'icône d'aide (« aloezs ✈ScreaM » : aloezs tue, ScreaM aveugle)
        team = "|" in raw or bool(re.match(r"\s*[A-Z0-9]{2,}[^a-z]", raw))
        return line[0][1] <= cfg.killer_max_x and (same(k, player) or (long and same(k[:len(player)], player))
                                                   or (long and team and same(k[-len(player):], player)))
    lines = [[] if row.get("paused") else [line for line in _lines(feed_items(row, cfg)) if mine(line)] for row in rows]
    counts = [len(found) for found in lines]
    # creux d'une seule image (ligne mal lue) comblé par ses voisines
    level = [max(n, min(counts[i - 1], counts[i + 1])) if 0 < i < len(counts) - 1 else n for i, n in enumerate(counts)]
    # victime lisible (CS2, Valorant) : chaque nouvelle victime est un kill, même si une ancienne ligne part au même
    # moment (le nombre de lignes ne bouge pas) ; la même victime revue dans les DEDUP_S secondes est la même ligne
    recent: list[tuple[float, str]] = []
    out: list[float] = []
    for i, found in enumerate(lines):
        t = rows[i]["t"]
        recent = [(t2, v) for t2, v in recent if t - t2 <= DEDUP_S]
        fresh = unread = 0
        for line in found:
            victim = norm(line[-1][0]) if len(line) > 1 and line[-1][1] >= cfg.victim_min_x else ""
            if len(victim) < 2:
                unread += 1
                continue
            if not any(same_victim(victim, v) for _, v in recent):
                fresh += 1
                if log is not None:              # trace pour la vérification : texte lu de chaque ligne comptée
                    log.append([round(t, 1), " | ".join(item[0] for item in line)])
            recent.append((t, victim))
        # hausse du nombre de lignes : seules celles dont la victime est illisible peuvent compter en plus (une ligne
        # à victime connue déjà vue, réapparue après un creux de lecture, n'est pas un nouveau kill)
        extra = min(unread, level[i] - (level[i - 1] if i else 0) - fresh)
        if log is not None and extra > 0:
            log.append([round(t, 1), f"+{extra} (lignes) " + " / ".join(" | ".join(it[0] for it in ln) for ln in found)])
        out += [t] * (fresh + max(0, extra))
    return out


def counter_steps(rows: list[dict], cfg: CounterCfg) -> list[tuple[float, int]]:
    """Moments où le compteur de kills du joueur change : valeur lue deux fois de suite (lectures isolées écartées)."""
    pattern = re.compile(cfg.re, re.IGNORECASE)
    reads = [(row["t"], int(m.group(1))) for row in rows
             if (m := pattern.search(row.get("counter") or "")) and int(m.group(1)) < 60]
    steps: list[tuple[float, int]] = []
    for (t1, a), (t2, b) in pairwise(reads):
        if a == b and t2 - t1 <= 3 * EVERY_S and (not steps or steps[-1][1] != a):
            steps.append((t1, a))
    return steps


def infer_player(kills: list[tuple[float, str]], steps: list[tuple[float, int]],
                 names: list[str]) -> str | None:
    """Pseudo du joueur : le tueur dont les kills tombent au moment où son compteur change (le compteur ne compte que
    ses kills : une coïncidence suffit, la plus fréquente l'emporte), sinon le pseudo le plus lu dans son HUD (au
    moins 5 lectures). Un compteur qui repart d'une valeur plus basse est une nouvelle partie, pas un kill de moins."""
    rises = [t for t, n in steps[1:] if n >= 1]     # la 1re valeur lue était déjà affichée : pas un kill vu
    score: Counter[str] = Counter()
    for t, killer in kills:
        gaps = [abs(r - t) for r in rises if -3.0 <= r - t <= 4.0]
        if gaps:                     # un kill pile au moment où le compteur change compte plus qu'un kill voisin
            key = next((k for k in score if same(k, killer)), killer)
            score[key] += 1 / (1 + min(gaps))
    if score:
        return score.most_common(1)[0][0]
    votes: Counter[str] = Counter()
    for name in filter(None, (norm(n) for n in names)):
        votes[next((k for k in votes if same(k, name)), name)] += 1
    if votes:
        best, n = votes.most_common(1)[0]
        if n >= 5:
            return best
    return None


def counter_kills(steps: list[tuple[float, int]], max_jump: int = 5) -> list[float]:
    """Kills du joueur lus sur son propre compteur : une hausse de n compte n kills. Une baisse est une nouvelle
    partie ; un saut plus grand que `max_jump`, une erreur de lecture."""
    out: list[float] = []
    for (_, a), (t, b) in pairwise(steps):
        if 0 < b - a <= max_jump:
            out += [t] * (b - a)
    return out


def feed_items(row: dict, cfg: FeedCfg) -> list[Item]:
    """Textes du fil d'une image ; sans les textes sans lettre si le jeu l'exige (ils se rangeraient dans les lignes
    et prendraient la place du tueur)."""
    items = row.get("feed") or []
    return [i for i in items if re.search(r"[^\W\d_]", i[0])] if cfg.names_only else items


def killer_of(text: str) -> str:
    """Tueur d'un texte « tueur + passeur » (CS2 écrit l'aide au kill ainsi) : la partie avant le « + »."""
    return re.split(r"\s*\+\s*", text, maxsplit=1)[0]


def highlighted_player(rows: list[dict], cfg: FeedCfg) -> str | None:
    """Joueur des jeux qui surlignent ses lignes du fil : le nom surligné le plus fréquent (au moins 3 fois), qu'il
    tue ou meure. Un nom d'un autre joueur surligné par erreur reste rare face au sien."""
    votes: Counter[str] = Counter()
    for row in rows:
        if row.get("paused"):
            continue
        for item in feed_items(row, cfg):
            if len(item) < 4 or item[3] < cfg.highlight.min:
                continue
            for part in re.split(r"\s*\+\s*", item[0]):      # « tueur + passeur » : deux noms
                name = norm(part)
                if len(name) >= 2 and not name.isdigit():
                    # même joueur sous un préfixe d'équipe (« LEGEND | ScreaM ») : même vote
                    key = next((k for k in votes if same(k, name) or (min(len(k), len(name)) >= 4 and (
                        name.endswith(k) or k.endswith(name)))), name)
                    votes[key] += 1
    best = votes.most_common(1)
    return best[0][0] if best and best[0][1] >= 3 else None


def series(times: list[float], gap: float = SERIES_GAP_S) -> list[list[float]]:
    out: list[list[float]] = []
    for t in sorted(times):
        if out and t - out[-1][-1] <= gap:
            out[-1].append(t)
        else:
            out.append([t])
    return out


def kill_peaks(times: list[float], announced: list[tuple[float, int]] = (), gap: float = SERIES_GAP_S,
               names: dict[int, str] | None = None) -> list[Peak]:
    """Pics des kills du joueur : un par série (doublé, triplé…, la plus grande entre la série comptée et celle annoncée
    par le jeu), et un plus faible par kill isolé."""
    peaks = []
    for group in series(times, gap):
        size = max([len(group)] + [n for t, n in announced if group[0] - 2 <= t <= group[-1] + 6])
        if size >= 2:
            label = (names or {}).get(size) or SERIES_NAMES.get(size, f"série de {size} kills")
            peaks.append(Peak(group[0], min(1.0, 0.5 + 0.2 * size), GAME, label, span=group[-1] - group[0]))
        else:
            peaks.append(Peak(group[0], 0.4, GAME, "kill"))
    return peaks


def spread_pause(rows: list[dict], game: GameCfg, before_s: float = 30.0) -> None:
    """Échauffement vu par moments seulement (« Warmup » souvent caché par un bandeau) : la période autour est écartée,
    depuis 30 s avant (au plus jusqu'à la reprise précédente ; le motif revient toutes les quelques secondes, et le
    round au couteau qui précède le choix des côtés compte) jusqu'à la reprise suivante (« Match starting »).
    Une lecture isolée (sans autre à moins d'une minute) est une erreur de lecture : ignorée."""
    if not game.resume:
        return
    resume = re.compile(game.resume, re.IGNORECASE)
    starts = [r["t"] for r in rows if resume.search(" ".join([r.get("pause") or ""] + [i[0] for i in r.get("feed") or []]))]
    marks = [r["t"] for r in rows if r.get("warmup")]
    seen = [t for t in marks if any(0 < abs(t - u) <= 60 for u in marks)]
    for r in rows:                               # lecture isolée : l'image elle-même n'est pas une pause
        if r.get("warmup") and r["t"] not in seen:
            r["paused"] = False
    for t in seen:
        prev = max([s for s in starts if s <= t], default=float("-inf"))
        nxt = min([s for s in starts if s > t], default=t + 60)
        lo = max(prev, t - before_s)
        for r in rows:
            if lo <= r["t"] < nxt:
                r["paused"] = True


def events(rows: list[dict], game: GameCfg, log: list | None = None) -> tuple[str | None, list[Peak]]:
    """Joueur reconnu et pics de ses kills, à partir des lectures image par image."""
    spread_pause(rows, game)
    steps = counter_steps(rows, game.counter) if game.counter else []
    feed = feed_kills(rows, game.feed) if game.feed else []
    logged = log_kills(rows, game.log) if game.log else []
    kills = [(t, k) for t, k, _, _ in feed] + [(t, k) for t, k, _ in logged]
    team = [(t, k) for t, k, _, mark in feed if mark]
    # insigne d'équipe : seuls ses membres peuvent être le joueur ; le compteur tranche entre eux
    if game.feed and game.feed.highlight:      # CS2, Valorant : lignes du joueur surlignées
        player = highlighted_player(rows, game.feed)
    else:
        player = infer_player(team or kills, steps, [row.get("name") or "" for row in rows])
    own = counter_kills(steps) if game.counter and game.counter.own else []
    if player is None and not own:
        return None, []
    # compteur propre au joueur : il fait foi (le journal du jeu n'écrit pas tous les kills) ; sinon kills à son nom
    solo = solo_kills(rows, game.feed, player, log) if game.feed and game.feed.solo and player else []
    mine = own or solo or sorted({t for t, k in kills if same(k, player)})
    announced = [(t, n) for t, k, n in logged if n >= 2 and player and same(k, player)]
    return player or "", kill_peaks(mine, announced, game.series_gap_s, game.series_names)


# ---- images et OCR ----

def twitch_stream(url: str, height: int = HEIGHT) -> str:
    """Adresse du flux vidéo d'une rediff Twitch (variante la plus légère encore lisible : 720p30, sinon 720p60, 480p,
    sinon l'originale), lue directement par ffmpeg : rien n'est téléchargé sur le disque (une rediff 1080p60 de 2 h 30
    pèse près de 7 Go)."""
    import yt_dlp
    fmt = "720p30/720p/720p60/480p30/480p/best[height<=720]/best" if height <= 720 else \
        "1080p30/1080p/1080p60/best[height<=1080]/best"
    from clipfactory import twitch_auth
    with yt_dlp.YoutubeDL({"quiet": True, "format": fmt,
                           **twitch_auth.ydl_opts(url, allowed=twitch_auth.active())}) as ydl:
        return ydl.extract_info(url, download=False)["url"]


def download_video(url: str, dest: Path, window: tuple[float, float] | None = None) -> Path:
    """Vidéo seule en 720p au plus (lien Twitch ou YouTube), limitée à la plage analysée."""
    import yt_dlp

    from clipfactory import twitch_auth, youtube_auth
    opts = {"format": "bv*[height<=720][vcodec^=avc1]/bv*[height<=720]/b[height<=720]/worst",
            "outtmpl": str(dest.with_suffix(".%(ext)s")), "quiet": True, "noprogress": True,
            **youtube_auth.ydl_opts(url), **twitch_auth.ydl_opts(url, allowed=twitch_auth.active())}
    if window:
        opts["download_ranges"] = yt_dlp.utils.download_range_func(None, [window])
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        return Path(ydl.prepare_filename(info))


def _crop(frame: np.ndarray, box: Box) -> np.ndarray:
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = box
    return frame[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]


THREADS = int(os.environ.get("CF_KILLS_OCR_THREADS", "0")) or -1   # par processus (lecture parallèle : 2)
FFMPEG_THREADS = "2"          # décodage des seules images clés : 2 threads suffisent


def cpus() -> int:
    """Cœurs vraiment alloués au conteneur (quota cgroup, affinité). os.cpu_count() compte ceux de la machine
    physique (64 et plus sur RunPod) : autant de threads par processus dépassent la limite du conteneur
    (« Can't spawn new thread ») et ffmpeg s'arrête au début de la tranche."""
    n = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 2)
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()[:2]
        if quota != "max":
            n = min(n, max(1, -(-int(quota) // int(period))))
    except (OSError, ValueError):
        pass
    return max(1, n)


def ocr_threads() -> int:
    """Threads du moteur OCR de ce processus : ceux donnés (tranche de la lecture parallèle), sinon les cœurs du
    conteneur. Jamais le réglage par défaut d'onnxruntime (un thread par cœur de la machine physique : sur RunPod,
    « Can't spawn new thread » et plus aucun texte lu, d'où « joueur non reconnu » sur une plage courte)."""
    return THREADS if THREADS > 0 else max(1, min(8, cpus() - 1))


@lru_cache(maxsize=4)
def _engine(side: int = 480):
    import cv2
    from rapidocr_onnxruntime import RapidOCR  # image GPU seulement
    cv2.setNumThreads(1)                         # quel que soit le chemin (tranche ou processus unique)
    # texte du HUD toujours horizontal : pas de classement de l'orientation ; zones agrandies à `side` px (736 par
    # défaut dans RapidOCR : 3 fois plus lent, utile seulement au texte très petit)
    return RapidOCR(use_cls=False, intra_op_num_threads=ocr_threads(), inter_op_num_threads=1,
                    det_limit_type="min", det_limit_side_len=side)


def read_box(frame: np.ndarray, box: Box, side: int = 480, highlight: HighlightCfg | None = None) -> list[Item]:
    crop = _crop(frame, box)
    if crop.size == 0:
        return []
    result, _ = _engine(side)(crop)
    width, scale = crop.shape[1], HEIGHT / frame.shape[0]       # hauteur ramenée au 720p (regroupement en lignes)
    mark = (lambda q: _highlight(crop, q, highlight)) if highlight else (lambda q: _mark(crop, q))
    if highlight and highlight.lead_max:         # 5e valeur : écart entre le bord du cadre et le texte (HighlightCfg)
        k = frame.shape[0] / 1080
        return [(r[1], r[0][0][0] / width, r[0][0][1] * scale, mark(r[0]), _lead(crop, r[0], highlight, k))
                for r in (result or [])]
    return [(r[1], r[0][0][0] / width, r[0][0][1] * scale, mark(r[0])) for r in (result or [])]


def _lead(crop: np.ndarray, quad, cfg: HighlightCfg, k: float = 1.0) -> float:
    """Écart (px en 1080p) entre le début du texte et le bord gauche du cadre surligné au-dessus de lui : le premier
    trait rouge rencontré en remontant depuis le haut du texte (celui de sa ligne, pas celui de la ligne d'au-dessus),
    suivi vers la gauche à travers les petits trous. 0 si le texte n'est pas sous un cadre."""
    import cv2
    xs, ys = [p[0] for p in quad], [p[1] for p in quad]
    x0, top = int(min(xs)), int(min(ys))
    band = crop[max(0, top - int(18 * k)):max(0, top), :]
    if band.size == 0 or x0 >= crop.shape[1]:
        return 0.0
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    h, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    lo, hi = cfg.hue
    red = (((h >= lo) & (h <= hi)) if lo <= hi else ((h >= lo) | (h <= hi))) & (sat >= cfg.s_min) & (val >= cfg.v_min)
    gaps, hole = [], int(4 * k) + 1
    for row in red[::-1]:                        # du plus proche du texte au plus haut
        if not row[x0:x0 + int(8 * k) + 1].any():
            if gaps:
                break                            # fin du trait de sa ligne
            continue
        x, miss = x0, 0
        while x > 0 and miss <= hole:
            x -= 1
            miss = 0 if row[x] else miss + 1
        gaps.append((x0 - (x + miss)) / k)
    return max(gaps) if gaps else 0.0            # rangées du même trait : la plus continue


def _highlight(crop: np.ndarray, quad, cfg: HighlightCfg) -> float:
    """Part de pixels de la couleur de surlignage du jeu autour du texte (portrait compris si la marge est large)."""
    import cv2
    xs, ys = [p[0] for p in quad], [p[1] for p in quad]
    region = crop[max(0, int(min(ys)) - cfg.pad_y):int(max(ys)) + cfg.pad_y,
                  max(0, int(min(xs)) - cfg.pad_x):int(max(xs)) + cfg.pad_x]
    if region.size == 0:
        return 0.0
    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    lo, hi = cfg.hue
    h = hsv[:, 0]
    in_hue = ((h >= lo) & (h <= hi)) if lo <= hi else ((h >= lo) | (h <= hi))
    return float(np.mean(in_hue & (hsv[:, 1] >= cfg.s_min) & (hsv[:, 2] >= cfg.v_min) & (hsv[:, 2] <= cfg.v_max)))


def _mark(crop: np.ndarray, quad) -> float:
    """Part de pixels jaune-orangé saturés autour du texte (insigne d'équipe)."""
    import cv2
    xs, ys = [p[0] for p in quad], [p[1] for p in quad]
    region = crop[max(0, int(min(ys)) - 2):int(max(ys)) + 2, max(0, int(min(xs)) - 4):int(max(xs)) + 4]
    if region.size == 0:
        return 0.0
    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    return float(np.mean((hsv[:, 0] >= 10) & (hsv[:, 0] <= 35) & (hsv[:, 1] >= 90) & (hsv[:, 2] >= 120)))


def frames(path: Path | str, start_s: float = 0.0, length_s: float | None = None,
           height: int = HEIGHT) -> Iterator[tuple[float, np.ndarray]]:
    """Une image toutes les 2 s, en 720p (ou `height`), images clés seulement (décodage rapide)."""
    # tranche d'un flux HLS : playlist locale dont les morceaux sont en ligne
    guard = ["-protocol_whitelist", "file,http,https,tcp,tls,crypto"] if str(path).endswith(".m3u8") else []
    probe = subprocess.run(["ffprobe", "-v", "error", *guard, "-select_streams", "v:0",
                            "-show_entries", "stream=width,height",
                            "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True).stdout
    first = next(line for line in probe.splitlines() if line.strip())     # un flux HLS peut en lister plusieurs
    w, h = (int(v) for v in first.strip().strip(",").split(",")[:2])
    width = int(round(w * height / h / 2) * 2)
    cmd = ["ffmpeg", "-v", "error", "-threads", FFMPEG_THREADS, "-skip_frame", "nokey", *guard]
    if start_s:
        cmd += ["-ss", str(start_s)]
    cmd += ["-i", str(path)] + (["-t", str(length_s)] if length_s else [])
    cmd += ["-vf", f"fps=1/{EVERY_S},scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    size = width * height * 3
    import tempfile
    with tempfile.TemporaryFile() as err, subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err) as proc:
        i = 0
        while chunk := proc.stdout.read(size):
            if len(chunk) < size:
                break
            yield i * EVERY_S, np.frombuffer(chunk, np.uint8).reshape(height, width, 3)
            i += 1
        if proc.wait():            # flux coupé, threads refusés… : jamais en silence (lecture partielle)
            err.seek(0)
            log.warning("ffmpeg (%s) arrêté après %d images, code %s : %s", Path(str(path)).name, i, proc.returncode,
                        err.read().decode(errors="replace").strip()[-300:])


def twitch_game(vod_id: str) -> str | None:
    """Catégorie (jeu) d'une rediff Twitch, par l'API publique du site (celle du chat) ; None si indisponible."""
    import httpx

    from clipfactory.moments.chat import GQL_CLIENT_ID, GQL_URL
    try:
        r = httpx.post(GQL_URL, headers={"Client-ID": GQL_CLIENT_ID}, timeout=20,
                       json={"query": f'query {{ video(id: "{int(vod_id)}") {{ game {{ name }} }} }}'})
        r.raise_for_status()
        return ((r.json().get("data") or {}).get("video") or {}).get("game", {}).get("name")
    except (httpx.HTTPError, ValueError, AttributeError):
        return None


def detect_game(title: str | None, path: Path | str, games: dict[str, GameCfg], duration_s: float,
                category: str | None = None) -> str | None:
    """Jeu de la vidéo : catégorie Twitch, sinon titre, sinon texte toujours affiché en jeu (8 images réparties)."""
    for key, game in games.items():
        if category and any(category.strip().lower() == c.lower() for c in game.twitch):
            return key
    for key, game in games.items():
        if title and re.search(game.title, title, re.IGNORECASE):
            return key
    hits: Counter[str] = Counter()
    for k in range(8):
        t = duration_s * (k + 0.5) / 8
        try:
            frame = next(frames(path, start_s=t, length_s=EVERY_S * 2), None)
        except (subprocess.CalledProcessError, ValueError):
            frame = None
        if frame is None:
            continue
        for key, game in games.items():
            text = " ".join(i[0] for i in read_box(frame[1], game.signature_box))
            if re.search(game.signature, text, re.IGNORECASE):
                hits[key] += 1
    best = hits.most_common(1)
    return best[0][0] if best and best[0][1] >= 3 else None


def read_video(path: Path | str, game: GameCfg, start_s: float = 0.0, length_s: float | None = None,
               on_progress=None) -> list[dict]:
    """Lectures image par image des zones du jeu ; une zone qui n'a pas changé n'est pas relue."""
    zones = {"feed": game.feed.box if game.feed else None, "counter": game.counter.box if game.counter else None,
             "name": game.name_box, "log": game.log.box if game.log else None,
             "pause": game.pause_box if game.pause or game.warmup else None,
             "timer": game.timer_box if game.timer_max_s else None}
    pause = re.compile(game.pause, re.IGNORECASE) if game.pause else None
    warmup = re.compile(game.warmup, re.IGNORECASE) if game.warmup else None
    prev: dict[str, tuple[np.ndarray, object]] = {}
    rows = []
    for t, frame in frames(path, start_s, length_s, game.height):
        row: dict = {"t": t}
        for key, box in zones.items():
            if box is None:
                continue
            crop = _crop(frame, box)
            old = prev.get(key)
            if old is not None and old[0].shape == crop.shape \
                    and float(np.mean(np.abs(old[0].astype(np.int16) - crop.astype(np.int16)))) < UNCHANGED:
                row[key] = old[1]
                continue
            items = read_box(frame, box, game.ocr_side, game.feed.highlight if key == "feed" and game.feed else None)
            value = items if key == "feed" else " ".join(i[0] for i in items) if key in ("counter", "name", "pause", "timer") \
                else [" ".join(i[0] for i in line) for line in _lines(items)]
            prev[key] = (crop.copy(), value)
            row[key] = value
        texts = " ".join([row.get("pause") or ""] + [i[0] for i in row.get("feed") or []])
        if pause and pause.search(texts):
            row["paused"] = True                 # menu ouvert par-dessus le jeu : kills et noms de cette image ignorés
        clock = re.search(r"(\d{1,2})\s*[:.]\s*(\d{2})", row.get("timer") or "")
        if clock and int(clock.group(1)) * 60 + int(clock.group(2)) > game.timer_max_s:
            row["paused"] = True                 # minuteur trop long pour une manche : deathmatch d'entraînement
        if warmup and warmup.search(texts):
            row["paused"] = row["warmup"] = True     # échauffement : étendu à toute la période (spread_pause)
        rows.append(row)
        if on_progress and length_s:
            on_progress(min(100.0, 100 * t / length_s))
    return rows


def _read_part(args: tuple) -> list[dict]:
    path, game, start, length, shift, threads = args
    global THREADS
    THREADS = threads                            # processus neuf : le moteur n'est pas encore créé
    import cv2
    cv2.setNumThreads(1)                         # sinon un thread par cœur de la machine physique, par processus
    return [{**row, "t": row["t"] + shift} for row in read_video(path, game, start, length)]  # fichier ou flux


def hls_slices(url: str, start_s: float, part: float, count: int) -> list[tuple[str, float]]:
    """Tranches d'un flux HLS en playlists locales lues depuis leur début : ffmpeg ne sait pas sauter dans une rediff
    Twitch fMP4 (chaque tranche après la première ne lisait rien). Renvoie (playlist, décalage depuis `start_s`)."""
    import tempfile

    import httpx

    from clipfactory.moments.audio import sub_playlist
    text = httpx.get(url, timeout=30, follow_redirects=True).raise_for_status().text
    folder = Path(tempfile.mkdtemp(prefix="hls-"))
    out = []
    for k in range(count):
        a = start_s + k * part
        sub, t0 = sub_playlist(text, url, a, a + part)
        path = folder / f"part{k}.m3u8"
        path.write_text(sub, encoding="utf-8")
        out.append((str(path), t0 - start_s))
    return out


def read_video_parallel(path: Path | str, game: GameCfg, start_s: float = 0.0, length_s: float = 0.0,
                        on_progress=None, workers: int | None = None) -> list[dict]:
    """Même lecture que `read_video`, la vidéo découpée en tranches lues en parallèle (un processus par tranche) :
    environ 10 min de calcul par heure de rediff sur un seul cœur."""
    workers = workers or max(1, min(6, cpus() - 1))
    if workers == 1 or length_s < 600:
        if isinstance(path, str) and ".m3u8" in path and start_s:   # plage d'une rediff : jamais de saut dans le flux
            (sub, shift), = hls_slices(path, start_s, length_s, 1)
            return [{**row, "t": row["t"] + shift} for row in read_video(sub, game, 0.0, length_s, on_progress)]
        return read_video(path, game, start_s, length_s, on_progress)
    part = length_s / workers
    threads = max(1, cpus() // workers)
    if isinstance(path, str) and ".m3u8" in path:      # flux HLS (rediff Twitch) : une petite playlist par tranche
        jobs = [(pl, game, 0.0, part, shift, threads) for pl, shift in hls_slices(path, start_s, part, workers)]
    else:
        jobs = [(str(path), game, start_s + k * part, part, k * part, threads) for k in range(workers)]
    rows: list[dict] = []
    with ProcessPoolExecutor(workers) as pool:
        futures = [pool.submit(_read_part, job) for job in jobs]
        for done, future in enumerate(as_completed(futures), 1):
            rows += future.result()
            if on_progress:
                on_progress(100 * done / workers)
    return sorted(rows, key=lambda r: r["t"])
