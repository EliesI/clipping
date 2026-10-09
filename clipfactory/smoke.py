"""Test de bout en bout de la prod, à lancer après un déploiement ou une release GPU :
`docker compose exec api python -m clipfactory.smoke`.

Un compte dédié (smoke@clipy.fr : sans limite, sans e-mail, hors indicateurs) passe par l'API publique comme un
client : il ajoute trois courtes sources (rediff Twitch gaming avec des kills, podcast YouTube, fichier envoyé),
attend la recherche des moments, choisit le meilleur, attend le clip rendu et sa miniature. Résumé sur Telegram ;
les vidéos du test sont supprimées si tout passe (gardées en cas d'échec, pour l'enquête)."""
import logging
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx
from sqlalchemy import select

from clipfactory.accounts import COOKIE, open_session
from clipfactory.alerts import telegram
from clipfactory.db.models import AppUser, Video
from clipfactory.db.session import session_factory
from clipfactory.settings import get_settings

log = logging.getLogger("clipfactory.smoke")
EMAIL, USERNAME = "smoke@clipy.fr", "smoke-e2e"
SEARCH_TIMEOUT_S = 25 * 60
CLIP_TIMEOUT_S = 30 * 60
POLL_S = 15


@dataclass
class Scenario:
    name: str
    kind: str
    url: str | None = None                       # lien ajouté tel quel (avec sa plage)
    upload_from: str | None = None               # sinon : extrait téléchargé ici puis envoyé comme un fichier
    start_s: float = 0
    end_s: float = 300
    kills: bool = False                          # gaming : la lecture des kills doit aboutir


SCENARIOS = [
    # rediff Twitch récente (fMP4), triplé de FemboiSeeker67 vers 4306 s
    Scenario("gaming Twitch", "gaming", url="https://www.twitch.tv/videos/2893566610", start_s=4200, end_s=4500,
             kills=True),
    Scenario("podcast YouTube", "podcast", url="https://www.youtube.com/watch?v=8_iJspV626o", start_s=600, end_s=900),
    Scenario("fichier envoyé", "podcast", upload_from="https://www.youtube.com/watch?v=8_iJspV626o",
             start_s=1500, end_s=1740),
]


def smoke_user(s) -> AppUser:
    user = s.scalar(select(AppUser).where(AppUser.email == EMAIL))
    if user is None:
        now = datetime.now(timezone.utc)
        user = AppUser(email=EMAIL, username=USERNAME, email_verified_at=now, terms_accepted_at=now)
        s.add(user)
    user.unlimited, user.exclude_from_stats, user.notify_clips_ready = True, True, False
    s.flush()
    return user


def cleanup(sf) -> None:
    """Supprime toutes les vidéos du compte de test (origines et passages) avec leurs fichiers."""
    from clipfactory.api.admin import delete_video
    with sf() as s:
        user = s.scalar(select(AppUser).where(AppUser.email == EMAIL))
        if user is None:
            return
        ids = list(s.scalars(select(Video.id).where(Video.owner_id == user.id)))
    for vid in ids:
        with sf() as s:
            if s.get(Video, vid) is not None:
                delete_video(vid, s)


class Client:
    def __init__(self, base: str, token: str):
        origin = base.split("/backend")[0]
        self.http = httpx.Client(base_url=base, cookies={COOKIE: token}, timeout=60, follow_redirects=False,
                                 headers={"Origin": origin})

    def get(self, path: str):
        r = self.http.get(path)
        r.raise_for_status()
        return r.json()

    def post(self, path: str, body: dict):
        r = self.http.post(path, json=body)
        r.raise_for_status()
        return r.json()


def upload(c: Client, sc: Scenario) -> str:
    """Extrait de la source, envoyé par l'API d'envoi de fichiers (parties, puis validation)."""
    from clipfactory.pipeline.ingest import download
    with tempfile.TemporaryDirectory() as d:
        src, _ = download(sc.upload_from, Path(d), (sc.start_s, sc.end_s))
        mp4 = Path(d) / "extrait.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-c", "copy", "-movflags", "+faststart",
                        str(mp4)], check=True)
        data = mp4.read_bytes()
    up = c.post("/me/uploads", {"filename": "smoke.mp4", "size": len(data)})
    size = up["part_size"]
    for n in range(up["parts"]):
        r = c.http.put(f"/me/uploads/{up['upload_id']}/parts/{n + 1}", content=data[n * size:(n + 1) * size])
        r.raise_for_status()
    c.post(f"/me/uploads/{up['upload_id']}/complete", {})
    return up["upload_id"]


def wait(what: str, check, timeout_s: float):
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(POLL_S)
    raise TimeoutError(f"{what} : rien après {int(timeout_s / 60)} min")


def run_one(c: Client, sc: Scenario) -> tuple[bool, str, int | None]:
    """(réussi, détail, vidéo d'origine) ; chaque étape a son délai maximal."""
    t0 = time.monotonic()
    video_id = None
    try:
        body = {"kind": sc.kind, "start_s": sc.start_s, "end_s": sc.end_s}
        if sc.url:
            body["url"] = sc.url
        else:
            body = {"kind": sc.kind, "upload_id": upload(c, sc)}
        video_id = c.post("/me/videos", body)["id"]
        if c.get(f"/me/videos/{video_id}/moments")["state"] != "choosing":
            def searched():
                d = c.get(f"/me/videos/{video_id}/moments")
                if d["state"] in ("failed", "no_clips"):
                    raise RuntimeError(f"recherche : {d['state']}")
                return d if d["state"] == "choosing" else None
            data = wait("recherche des moments", searched, SEARCH_TIMEOUT_S)
        else:
            data = c.get(f"/me/videos/{video_id}/moments")
        moments = data["moments"]
        if not moments:
            raise RuntimeError("aucun moment proposé")
        if sc.kills and (data.get("game") or {}).get("status") != "ok":
            raise RuntimeError(f"kills non lus : {data.get('game')}")
        kills = sum(1 for m in moments for x in m["sources"] if x.get("kind") == "game")
        if sc.kills and not kills:
            raise RuntimeError("aucun signal de kill dans les moments")
        best = max(moments, key=lambda m: m["potential"])
        c.post(f"/me/videos/{video_id}/moments", {"moment_ids": [best["id"]]})

        def rendered():
            mine = [v for v in c.get("/me/videos") if v["parent_id"] == video_id]
            clips = [cl for v in mine for cl in v["clips"]]
            if any(cl["status"] == "failed" for cl in clips):
                raise RuntimeError("rendu en échec")
            return next((cl for cl in clips if cl["has_render"] and cl["status"] in ("ready", "to_review")), None)
        clip = wait("rendu du clip", rendered, CLIP_TIMEOUT_S)
        thumb = c.http.get(f"/clips/{clip['id']}/thumb.jpg?v={clip.get('thumb_v') or 0}")
        if thumb.status_code != 307:
            raise RuntimeError(f"miniature : HTTP {thumb.status_code}")
        image = httpx.get(thumb.headers["location"], timeout=60)
        if image.status_code != 200 or image.content[:2] != b"\xff\xd8":
            raise RuntimeError("miniature illisible")
        extra = f", {kills} signaux de kills" if sc.kills else ""
        return True, f"{len(moments)} moments{extra}, clip rendu en {int((time.monotonic() - t0) / 60)} min", video_id
    except Exception as e:  # noqa: BLE001 — chaque scénario rend compte de son propre échec
        return False, f"{type(e).__name__} : {str(e)[:200]}", video_id


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    sf = session_factory()
    cleanup(sf)                                 # restes d'un test précédent (sinon « vidéo déjà ajoutée »)
    with sf() as s:
        token = open_session(s, smoke_user(s))
        s.commit()
    base = f"{get_settings().site_url.rstrip('/')}/backend"
    c = Client(base, token)
    t0 = time.monotonic()
    with ThreadPoolExecutor(len(SCENARIOS)) as pool:
        results = list(pool.map(lambda sc: run_one(c, sc), SCENARIOS))
    ok = all(r[0] for r in results)
    lines = [f"{'✅' if r[0] else '❌'} {sc.name} : {r[1]}" + ("" if r[0] else f" (vidéo {r[2]})")
             for sc, r in zip(SCENARIOS, results)]
    text = (f"{'✅ Test de bout en bout réussi' if ok else '❌ Test de bout en bout en échec'} "
            f"({int((time.monotonic() - t0) / 60)} min)\n" + "\n".join(lines))
    print(text, flush=True)
    telegram(text)
    if ok:
        cleanup(sf)                             # vidéos d'origine et passages (un passage survit à son origine)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
