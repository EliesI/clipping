"""Signal du chat : replay de la VOD (API GraphQL publique de Twitch, non officielle), réduit à des compteurs par
seconde — aucun message ni pseudo n'est gardé — puis pics de débit par rapport au rythme normal du stream."""
import logging
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass

import httpx
import numpy as np

from clipfactory.moments.config import ChatCfg
from clipfactory.moments.peaks import CHAT, Peak, rolling_median, runs

log = logging.getLogger(__name__)
GQL_URL = "https://gql.twitch.tv/gql"
GQL_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"
COMMENTS_HASH = "b70a3591ff0f4e0313d126c6a1502d79a1c02baebb288227c582044aa76adf6a"
CLIP_WORD = re.compile(r"\bclip", re.IGNORECASE)


@dataclass
class ChatCounts:
    messages: list[int]
    emotes: list[int]
    clips: list[int]


def count_chat(comments: Iterable[tuple[float, str]], duration_s: float, cfg: ChatCfg) -> ChatCounts:
    """`duration_s` inconnue (0) : la longueur suit le dernier message."""
    comments = list(comments)
    n = int(max(duration_s, max((o for o, _ in comments), default=0))) + 1
    msgs, emo, clp = [0] * n, [0] * n, [0] * n
    emotes = set(cfg.emotes)
    for offset, text in comments:
        i = int(offset)
        if not 0 <= i < n:
            continue
        msgs[i] += 1
        if any(tok in emotes for tok in text.split()):
            emo[i] += 1
        if CLIP_WORD.search(text):
            clp[i] += 1
    return ChatCounts(msgs, emo, clp)


def chat_peaks(counts: ChatCounts, cfg: ChatCfg) -> list[Peak]:
    msgs = np.asarray(counts.messages, dtype=float)
    if msgs.sum() == 0:
        return []
    kernel = np.ones(cfg.window_s)
    rate = np.convolve(msgs, kernel, mode="same")
    emo = np.convolve(np.asarray(counts.emotes, dtype=float), kernel, mode="same")
    clips = np.convolve(np.asarray(counts.clips, dtype=float), kernel, mode="same")
    normal = np.maximum(rolling_median(rate, cfg.baseline_s), cfg.min_rate)
    excess = rate / normal
    peaks = []
    for a, b in runs(excess >= cfg.ratio):
        i = a + int(np.argmax(excess[a:b]))
        share = emo[i] / rate[i] if rate[i] else 0.0
        strength = min(1.0, excess[i] / (cfg.ratio * 2) + (cfg.emote_boost * share if share >= 0.3 else 0.0))
        detail = f"chat ×{excess[i]:.0f}" + (", rires" if share >= 0.3 else "")
        peaks.append(Peak(max(0.0, i - cfg.delay_s), strength, CHAT, detail))
    for a, b in runs(clips >= cfg.clip_min):
        i = a + int(np.argmax(clips[a:b]))
        peaks.append(Peak(max(0.0, i - cfg.delay_s), 0.7, CHAT, "le chat demande un clip"))
    return peaks


def _page(http: httpx.Client, vod_id: str, offset: int) -> tuple[list[tuple[str, float, str]], bool]:
    """Commentaires à partir de `offset` (s). Pagination par position : celle par curseur exige un jeton d'intégrité."""
    r = http.post(GQL_URL, headers={"Client-ID": GQL_CLIENT_ID}, timeout=20, json=[{
        "operationName": "VideoCommentsByOffsetOrCursor",
        "variables": {"videoID": vod_id, "contentOffsetSeconds": offset},
        "extensions": {"persistedQuery": {"version": 1, "sha256Hash": COMMENTS_HASH}}}])
    r.raise_for_status()
    body = r.json()[0]
    if body.get("errors"):
        raise ValueError(body["errors"][0].get("message", "erreur GraphQL"))
    comments = body["data"]["video"]["comments"]
    out = [(e["node"]["id"], float(e["node"]["contentOffsetSeconds"]),
            "".join(f.get("text", "") for f in e["node"]["message"]["fragments"])) for e in comments["edges"]]
    return out, bool(comments["pageInfo"]["hasNextPage"])


def fetch_chat(vod_id: str, duration_s: float, cfg: ChatCfg, http: httpx.Client | None = None,
               start: float = 0.0) -> tuple[ChatCounts | None, str]:
    """Compteurs du chat de la VOD, ou (None, raison) si le replay est indisponible. `start` : seul le chat de
    [start, duration_s] est lu, compteurs relatifs à `start` (une tranche de rediffusion)."""
    http = http or httpx.Client()
    seen: set[str] = set()
    comments: list[tuple[float, str]] = []
    offset = int(start)
    try:
        while duration_s <= 0 or offset <= duration_s:
            page, more = _page(http, vod_id, offset)
            fresh = [(t, text) for cid, t, text in page if cid not in seen]
            seen.update(cid for cid, _, _ in page)
            comments += fresh
            if not page or not more:
                break
            offset = max(offset, int(max(t for _, t, _ in page))) + 1
            time.sleep(0.05)
    except httpx.HTTPError as e:
        log.warning("chat de la VOD %s temporairement indisponible : %s", vod_id, type(e).__name__)
        return None, f"chat temporairement indisponible : {type(e).__name__}"
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as e:
        log.warning("chat de la VOD %s indisponible : %s", vod_id, e)
        return None, f"chat indisponible : {e}"
    if start:
        comments = [(t - start, text) for t, text in comments]
    return count_chat(comments, max(duration_s - start, 0.0) if duration_s > 0 else 0.0, cfg), ""
