"""API Helix officielle de Twitch (jeton d'application) : informations d'une VOD, clips des spectateurs de cette VOD,
dernières rediffs d'une chaîne ; regroupement des clips proches et pics « clips des spectateurs »."""
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx

from clipfactory.moments.peaks import COMMUNITY, Peak

HELIX = "https://api.twitch.tv/helix"
TOKEN_URL = "https://id.twitch.tv/oauth2/token"
DURATION = re.compile(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$")


class TwitchUnavailable(Exception):
    pass


@dataclass
class VodInfo:
    id: str
    user_id: str
    login: str
    title: str
    created_at: datetime
    duration_s: float


@dataclass
class ClipInfo:
    id: str
    title: str
    views: int
    offset_s: float
    duration_s: float


@dataclass
class ClipGroup:
    t: float
    count: int
    views: int
    titles: list[str]


def parse_duration(s: str) -> float:
    m = DURATION.match(s)
    if not m or not any(m.groups()):
        raise ValueError(f"durée Twitch illisible : {s}")
    h, mi, se = (int(x or 0) for x in m.groups())
    return float(h * 3600 + mi * 60 + se)


def _vod(d: dict) -> VodInfo:
    return VodInfo(d["id"], d["user_id"], d["user_login"], d["title"],
                   datetime.fromisoformat(d["created_at"].replace("Z", "+00:00")), parse_duration(d["duration"]))


class TwitchApi:
    def __init__(self, client_id: str, secret: str, http: httpx.Client | None = None):
        if not (client_id and secret):
            raise TwitchUnavailable("identifiants Twitch absents (CF_TWITCH_CLIENT_ID / CF_TWITCH_CLIENT_SECRET)")
        self.client_id, self.secret, self.http = client_id, secret, http or httpx.Client(timeout=20)
        self._token: str | None = None

    def _auth(self) -> str:
        r = self.http.post(TOKEN_URL, data={"client_id": self.client_id, "client_secret": self.secret,
                                              "grant_type": "client_credentials"})
        r.raise_for_status()
        return r.json()["access_token"]

    def _get(self, path: str, params: dict) -> dict:
        for attempt in range(2):
            self._token = self._token or self._auth()
            r = self.http.get(f"{HELIX}{path}", params=params,
                              headers={"Client-Id": self.client_id, "Authorization": f"Bearer {self._token}"})
            if r.status_code == 401 and attempt == 0:
                self._token = None           # jeton expiré : un nouveau, une fois
                continue
            r.raise_for_status()
            return r.json()
        raise TwitchUnavailable("jeton Twitch refusé")

    def video(self, vod_id: str) -> VodInfo:
        data = self._get("/videos", {"id": vod_id})["data"]
        if not data:
            raise TwitchUnavailable(f"VOD {vod_id} introuvable")
        return _vod(data[0])

    def clips(self, vod: VodInfo, limit: int = 1000) -> list[ClipInfo]:
        params = {"broadcaster_id": vod.user_id, "first": 100,
                  "started_at": vod.created_at.isoformat().replace("+00:00", "Z"),
                  # fin de la VOD + 7 jours (clips faits depuis la rediff) : sans borne, les clips des streams
                  # suivants rempliraient les 1 000 résultats triés par vues
                  "ended_at": min(vod.created_at + timedelta(seconds=vod.duration_s, days=7),
                                  datetime.now(timezone.utc)).isoformat().replace("+00:00", "Z")}
        out: list[ClipInfo] = []
        seen = 0
        while seen < limit:
            body = self._get("/clips", params)
            for c in body["data"]:
                if c.get("video_id") == vod.id and c.get("vod_offset") is not None:
                    out.append(ClipInfo(c["id"], c["title"], int(c["view_count"]), float(c["vod_offset"]),
                                        float(c["duration"])))
            seen += len(body["data"])
            cursor = body.get("pagination", {}).get("cursor")
            if not cursor or not body["data"]:
                break
            params = {**params, "after": cursor}
        return out

    def archives(self, login: str, first: int = 20) -> list[VodInfo]:
        users = self._get("/users", {"login": login})["data"]
        if not users:
            raise TwitchUnavailable(f"chaîne {login} introuvable")
        return [_vod(d) for d in self._get("/videos", {"user_id": users[0]["id"], "type": "archive",
                                                        "first": first})["data"]]


def group_clips(clips: list[ClipInfo], gap_s: float = 30) -> list[ClipGroup]:
    """Clips dont les centres sont à moins de `gap_s` : un seul instant (centre pondéré par les vues)."""
    centers = sorted(((c.offset_s + c.duration_s / 2, c) for c in clips), key=lambda x: x[0])
    groups: list[list[tuple[float, ClipInfo]]] = []
    for item in centers:
        if groups and item[0] - groups[-1][-1][0] <= gap_s:
            groups[-1].append(item)
        else:
            groups.append([item])
    out = []
    for g in groups:
        views = sum(c.views for _, c in g)
        t = sum(t * max(c.views, 1) for t, c in g) / sum(max(c.views, 1) for _, c in g)
        out.append(ClipGroup(round(t, 1), len(g), views, [c.title for _, c in g]))
    return out


def community_peaks(groups: list[ClipGroup]) -> list[Peak]:
    if not groups:
        return []
    top = math.log1p(max(g.views for g in groups)) or 1.0
    return [Peak(g.t, round(math.log1p(g.views) / top, 3), COMMUNITY,
                 f"{g.count} clip{'s' if g.count > 1 else ''} de spectateurs ({g.views} vues)") for g in groups]
