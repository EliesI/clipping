"""Commande `clip` : passe par l'API (docker compose exec api clip …)."""
import json
import shutil
import time
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import quote

import httpx
import typer

from clipfactory.settings import get_settings

GPU_MODES = ("runpod", "local", "hybride")

app = typer.Typer(help="Usine à clips", no_args_is_help=True)


def client() -> httpx.Client:
    settings = get_settings()
    return httpx.Client(base_url=settings.api_url, timeout=30, headers={"X-Admin-Token": settings.admin_token})


def _call(method: str, path: str, **kwargs) -> dict | list:
    try:
        with client() as c:
            r = c.request(method, path, **kwargs)
    except httpx.HTTPError as e:
        typer.echo(f"API injoignable ({get_settings().api_url}) : {e}", err=True)
        raise typer.Exit(1)
    if r.status_code >= 400:
        typer.echo(f"erreur {r.status_code} : {r.text}", err=True)
        if r.status_code == 403 and "jeton d'administration" in r.text:
            typer.echo("indice : renseigne CF_ADMIN_TOKEN dans .env puis redémarre l'API (docker compose up -d api)",
                       err=True)
        raise typer.Exit(1)
    return r.json()


@app.command()
def add(source: str, profile: str = typer.Option("default", help="profil (compte ou campagne)")) -> None:
    """Soumet une vidéo (URL, ou fichier local copié dans data/inbox)."""
    if source.startswith(("http://", "https://")):
        body = {"url": source, "profile": profile}
    else:
        src = Path(source)
        if not src.is_file():
            typer.echo(f"fichier introuvable : {src}", err=True)
            raise typer.Exit(1)
        inbox = get_settings().data_dir / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        dest = inbox / src.name
        if dest.exists() and not dest.samefile(src):
            if dest.stat().st_size != src.stat().st_size or dest.read_bytes() != src.read_bytes():
                typer.echo(f"{dest} existe déjà avec un contenu différent : renommez le fichier.", err=True)
                raise typer.Exit(1)
        elif not dest.exists():
            shutil.copyfile(src, dest)
        body = {"path": src.name, "profile": profile}
    v = _call("POST", "/videos", json=body)
    typer.echo(f"vidéo {v['id']} {'déjà connue' if v['existing'] else 'ajoutée'} : {v['state']}")


@app.command()
def status(video_id: int | None = typer.Argument(None)) -> None:
    """État d'une vidéo (clips et temps par étape), ou des dernières vidéos."""
    if video_id is None:
        for v in _call("GET", "/videos"):
            typer.echo(f"{v['id']:>5}  {v['state']:<11} {v['title'] or v['url'] or ''}")
        return
    v = _call("GET", f"/videos/{video_id}")
    typer.echo(f"vidéo {v['id']} — {v['state']} — {v['title'] or v['url']}")
    if v["error"]:
        typer.echo(f"  erreur : {v['error']}")
    per_stage: dict[str, int] = defaultdict(int)
    for t in v["tasks"]:
        per_stage[t["kind"]] += t["duration_ms"] or 0
    for kind, ms in per_stage.items():
        typer.echo(f"  {kind:<11} {ms / 1000:8.1f} s")
    for c in v["clips"]:
        typer.echo(f"  #{c['id']:<5} {c['state']:<14} {c['qa_score'] if c['qa_score'] is not None else '-':>4}  "
                   f"{c['start_s']:.1f}-{c['end_s']:.1f}s  {c['title_idea']}")


@app.command("assign-owner")
def assign_owner(email: str, video: list[int] = typer.Option(None, help="vidéos précises (sinon toutes celles "
                                                                          "sans propriétaire)")) -> None:
    """Rattache des vidéos (et leurs clips) au compte du site EMAIL."""
    res = _call("POST", "/admin/assign-owner", json={"email": email, "video_ids": video or None})
    typer.echo(f"{len(res['video_ids'])} vidéo(s) rattachée(s) à {email}")


@app.command()
def cam(video_id: int, box: list[int] = typer.Argument(None, help="x y largeur hauteur, en pixels de la source"),
        none: bool = typer.Option(False, "--none", help="pas de webcam : mise en page automatique"),
        clear: bool = typer.Option(False, "--clear", help="oublie la webcam (nouvelle détection à la prochaine "
                                                         "analyse)")) -> None:
    """Corrige la webcam d'une vidéo (mise en page camsplit), puis relancer le rendu."""
    if (bool(box) + none + clear) != 1 or (box and len(box) != 4):
        typer.echo("indiquer x y largeur hauteur, ou --none, ou --clear", err=True)
        raise typer.Exit(2)
    res = _call("PUT", f"/admin/videos/{video_id}/cam", json={"box": [] if none else None if clear else box})
    cam_box = res["cam_box"]
    shown = ", ".join(map(str, cam_box)) if cam_box else "aucune (forcé)" if cam_box == [] else "à détecter"
    typer.echo(f"vidéo {video_id} : webcam {shown}")


@app.command("list")
def list_clips(state: str = typer.Option("to_review")) -> None:
    """Liste les clips dans un état donné."""
    for c in _call("GET", "/clips", params={"state": state}):
        typer.echo(f"#{c['id']:<5} vidéo {c['video_id']:<5} {c['qa_score'] if c['qa_score'] is not None else '-'}  {c['title_idea']}")


@app.command()
def rerender(clip_id: int, template: str = typer.Option(..., help="nom du modèle de style")) -> None:
    """Refait le rendu d'un clip avec un autre modèle de style (sans refaire l'analyse)."""
    t = _call("POST", f"/clips/{clip_id}/rerender", json={"template": template})
    typer.echo(f"tâche {t['id']} en file")


@app.command("regen-meta")
def regen_meta(clip_id: int) -> None:
    """Régénère titres, légendes et hashtags d'un clip (les textes retouchés à la main sont gardés)."""
    t = _call("POST", f"/clips/{clip_id}/regen-meta")
    typer.echo(f"tâche {t['id']} en file")


@app.command()
def retry(task_id: int) -> None:
    """Relance une tâche en échec."""
    t = _call("POST", f"/tasks/{task_id}/retry")
    typer.echo(f"tâche {t['id']} : {t['state']}")


def _sans_controle(text: str) -> str:
    """Retire les caractères de contrôle (codes ANSI/OSC) d'un texte saisi par un utilisateur ; garde les sauts de ligne."""
    return "".join(c for c in text if c == "\n" or c.isprintable())


@app.command()
def feedback(limit: int = typer.Option(20, help="nombre de retours affichés")) -> None:
    """Derniers retours envoyés depuis la page d'aide du site."""
    for f in _call("GET", "/admin/feedback", params={"limit": limit}):
        page, message = (_sans_controle(f[k]) for k in ("page", "message"))
        typer.echo(f"{f['created_at'][:16]}  {f['kind']:<4}  {f['email']}  {page}\n    {message}")


def _check_date(value: str | None) -> None:
    if value is None:
        return
    try:
        date.fromisoformat(value)
    except ValueError:
        typer.echo(f"date invalide : {value} (format AAAA-MM-JJ)", err=True)
        raise typer.Exit(2)


USAGE_HEAD = (f"{'min':>5} {'payés':>6} {'rendus':>6} {'illim.':>6} {'clips':>5} {'GPU':>9} {'GPU €':>7} "
              f"{'cerveau €':>9} {'total €':>8}")


def _usage_cols(r: dict) -> str:
    return (f"{r['minutes']:>5} {r['reserved']:>6} {r['refunded']:>6} {r['unlimited_minutes']:>6} {r['clips']:>5} "
            f"{r['gpu_s'] / 60:>7.1f}mn {r['gpu_eur']:>7.2f} {r['brain_eur']:>9.2f} {r['total_eur']:>8.2f}")


@app.command()
def marge(jours: int = typer.Option(30, "--jours", help="période (jours)")) -> None:
    """Marge réelle par formule (coûts de production seuls) : chiffre d'affaires des abonnés et coût GPU + cerveau
    de leurs vidéos sur la période ; à lancer chaque mois (cible : 60 %, Découverte 52 %)."""
    res = _call("GET", "/admin/margin", params={"days": jours})
    typer.echo(f"marge réelle sur {res['days']} jours (comptes de test écartés)")
    typer.echo(f"{'formule':<11} {'abonnés':>7} {'CA €':>9} {'coût €':>8} {'marge':>7} {'pire abonné':>12}")
    for r in res["plans"]:
        typer.echo(f"{r['plan']:<11} {r['subscribers']:>7} {r['revenue_eur']:>9.2f} {r['cost_eur']:>8.2f} "
                   f"{_pct(r['margin']):>7} {_pct(r['worst_user_margin']):>12}")


@app.command()
def usage(email: str | None = typer.Argument(None, help="compte (e-mail)"),
          depuis: str | None = typer.Option(None, "--depuis", help="vidéos ajoutées depuis AAAA-MM-JJ"),
          tous: bool = typer.Option(False, "--tous", help="un total par compte"),
          runpod: bool = typer.Option(False, "--runpod", help="facture RunPod par jour et écart avec la somme des "
                                                              "tâches")) -> None:
    """Minutes, crédits (payés, rendus, sans limite), clips, temps GPU, coût du cerveau et coût total."""
    _check_date(depuis)
    since = {"since": depuis} if depuis else {}
    if runpod:
        res = _call("GET", "/admin/runpod-billing", params=since)
        typer.echo(f"RunPod depuis {res['since']} (jours UTC ; facture relue chaque heure par le worker-io)")
        typer.echo(f"{'jour':<10} {'facturé €':>10} {'facturé':>9} {'tâches €':>9} {'tâches':>8} {'écart €':>9} "
                   f"{'écart':>8}")

        def line(label, r):
            billed = f"{r['billed_eur']:.2f}" if r.get("billed_eur") is not None else "-"
            gap = f"{r['gap_eur']:+.2f}" if r.get("gap_eur") is not None else "-"
            pct = f"{r['gap_pct']:.1f} %" if r.get("gap_pct") is not None else "-"
            secs = lambda v: f"{v / 60:.0f} min" if v is not None else "-"   # noqa: E731
            typer.echo(f"{label:<10} {billed:>10} {secs(r.get('billed_s')):>9} {r['tasks_eur']:>9.2f} "
                       f"{secs(r.get('tasks_s')):>8} {gap:>9} {pct:>8}")

        for r in res["days"]:
            line(r["day"], r)
        line("total", res["total"])
        return
    if tous:
        res = _call("GET", "/admin/usage", params={"all": "true", **since})
        typer.echo(f"{'compte':<34} {'vidéos':>6} {USAGE_HEAD}")
        for a in res["accounts"]:
            label = f"{a['email']}{' (illimité)' if a['is_unlimited'] else ''}"
            typer.echo(f"{label:<34} {a['videos']:>6} {_usage_cols(a)}")
        return
    if not email:
        typer.echo("indiquer un e-mail, ou --tous", err=True)
        raise typer.Exit(2)
    res = _call("GET", "/admin/usage", params={"email": email, **since})
    typer.echo(f"{'vidéo':>6} {'ajoutée':<10} {USAGE_HEAD}  titre")
    for r in res["videos"]:
        typer.echo(f"{r['video_id']:>6} {r['created_at'][:10]:<10} {_usage_cols(r)}  {_sans_controle(r['title'])[:60]}")
    typer.echo(f"{'total':>6} {'':<10} {_usage_cols(res['totals'])}")


@app.command()
def trafic(depuis: str | None = typer.Option(None, "--depuis", help="depuis AAAA-MM-JJ (défaut : 14 jours)"),
           par: str = typer.Option("source", "--par", help="source, campagne ou jour (tout confondu)")) -> None:
    """Visiteurs, inscrits, comptes ayant ajouté une vidéo et abonnés, jour par jour et par provenance (liens
    `?utm_source=…&utm_campaign=…`, sinon site d'origine) ; abonnés et revenu mensuel : cohorte du jour d'inscription."""
    _check_date(depuis)
    res = _call("GET", "/admin/traffic", params={"by": par, **({"since": depuis} if depuis else {})})
    label = {"source": "source", "campagne": "campagne", "jour": ""}[res["by"]]
    typer.echo(f"depuis {res['since']} (jours UTC ; comptes de test écartés)")
    typer.echo(f"{'jour':<10} {label:<22} {'visiteurs':>9} {'pages':>6} {'inscrits':>8} {'1re vidéo':>9} "
               f"{'abonnés':>7} {'€/mois':>7}")
    total = {"visitors": 0, "pages": 0, "signups": 0, "active": 0, "paying": 0, "mrr_eur": 0.0}

    def line(day: str, key: str, r: dict) -> None:
        typer.echo(f"{day:<10} {key[:22]:<22} {r['visitors']:>9} {r['pages']:>6} {r['signups']:>8} {r['active']:>9} "
                   f"{r['paying']:>7} {r['mrr_eur']:>7.0f}")

    for r in res["rows"]:
        line(r["day"], r["key"], r)
        for k in total:
            total[k] += r[k]
    line("total", "", total)


@app.command()
def unlimited(email: str, off: bool = typer.Option(False, "--off", help="retire l'accès sans limite")) -> None:
    """Compte sans limite (bêta) : aucun débit, tout reste tracé."""
    res = _call("PUT", f"/admin/users/{quote(email)}/unlimited", json={"unlimited": not off})
    typer.echo(f"{res['email']} : {'sans limite' if res['unlimited'] else 'crédits normaux'}")


@app.command()
def credits(target: str = typer.Argument(..., help="e-mail du compte, ou « check » (soldes = registre)"),
            ajuster: int | None = typer.Option(None, "--ajuster", help="quantité ajoutée (ou retirée si négative)"),
            unite: str = typer.Option("clips", "--unite", help="clips ou minutes (minutes d'analyse)"),
            note: str = typer.Option("", "--note", help="raison de l'ajustement (obligatoire avec --ajuster)"),
            pool: str = typer.Option("pack", "--pool", help="pack (jamais remis à zéro) ou monthly")) -> None:
    """Soldes (clips et minutes d'analyse) et derniers mouvements d'un compte ; ajustement manuel ; contrôle."""
    if target == "check":
        res = _call("GET", "/admin/credits-check")
        if res["ok"]:
            typer.echo("soldes conformes au registre")
            return
        for m in res["mismatches"]:
            typer.echo(f"{m['email']} (#{m['user_id']}) : solde {m['stored']} ≠ registre {m['ledger']} "
                       "(clips mois, clips packs, minutes mois, minutes packs)")
        raise typer.Exit(1)
    if unite not in ("clips", "minutes"):
        typer.echo("--unite : clips ou minutes", err=True)
        raise typer.Exit(2)
    if ajuster is not None:
        if not note.strip():
            typer.echo("--note obligatoire avec --ajuster", err=True)
            raise typer.Exit(2)
        _call("POST", f"/admin/credits/{quote(target)}",
              json={"delta": ajuster, "pool": pool, "unit": unite, "note": note})
    res = _call("GET", f"/admin/credits/{quote(target)}")
    c, m = res["balance"]["clips"], res["balance"]["minutes"]
    typer.echo(f"{res['email']}{' (sans limite)' if res['unlimited'] else ''} : {c['total']} clips "
               f"(mois {c['monthly']}, packs {c['pack']}) ; {m['total']} min d'analyse "
               f"(mois {m['monthly']}, packs {m['pack']})")
    for e in res["entries"]:
        extra = f" vidéo {e['video_id']}" if e["video_id"] else ""
        typer.echo(f"  {e['created_at'][:16]}  {e['delta']:>+6} {e['unit']:<7} {e['pool']:<7} {e['kind']:<15}{extra}  "
                   f"{_sans_controle(e['note'] or '')}")


@app.command("moments")
def moments_cmd(source: str = typer.Argument(..., help="Lien (rediff Twitch, YouTube…) ou fichier vidéo"),
                aveugle: bool = typer.Option(False, "--aveugle", help="Sans les clips des spectateurs"),
                sans_ia: bool = typer.Option(False, "--sans-ia", help="Signaux seuls, sans Opus (gratuit)"),
                en_json: bool = typer.Option(False, "--json", help="Sortie JSON brute")) -> None:
    """Moments forts proposés pour une vidéo (E1, sans compte). À lancer dans le conteneur worker-gpu."""
    import hashlib
    from dataclasses import asdict

    from clipfactory.moments.config import load_config
    from clipfactory.moments.detect import detect, parse_source
    from clipfactory.moments.propose import hms
    from clipfactory.settings import get_settings
    st = get_settings()
    src = parse_source(source)
    cache = st.data_dir / "moments" / (src.ref if src.kind == "twitch_vod"
                                       else hashlib.sha1(src.ref.encode()).hexdigest()[:16])
    det = detect(src, cache, load_config(st.config_dir), blind=aveugle, use_ai=not sans_ia)
    if en_json:
        typer.echo(json.dumps(asdict(det), ensure_ascii=False, indent=2))
        return
    for p in det.proposals:
        typer.echo(f"{'[x]' if p.prechecked else '[ ]'} {hms(p.start)}–{hms(p.end)}  {p.score:4.1f}  {p.title}"
                   f"  ({', '.join(p.reasons) or p.reason})")
    typer.echo(f"\n{len(det.proposals)} moments · {sum(p.prechecked for p in det.proposals)} pré-cochés · "
               f"IA {det.brain_eur:.2f} €")
    for why in det.missing:
        typer.echo(f"absent : {why}")


eval_app = typer.Typer(help="Banc de test de la détection des moments ; à lancer dans le conteneur worker-gpu",
                       no_args_is_help=True)
app.add_typer(eval_app, name="eval")


def _eval_file() -> Path:
    from clipfactory.settings import get_settings
    return get_settings().config_dir / "eval" / "twitch.yaml"


@eval_app.command("choisir")
def eval_choose(par_chaine: int = typer.Option(1, help="Rediffs par chaîne"),
                min_heures: float = typer.Option(2.0), min_clips: int = typer.Option(10)) -> None:
    """Ajoute au banc les dernières rediffs de chaque chaîne (assez longues, assez clippées) ; une petite chaîne sans
    rediff assez clippée donne sa rediff récente la plus clippée."""
    import yaml

    from clipfactory.moments.twitch_api import TwitchApi
    from clipfactory.settings import get_settings
    st = get_settings()
    api = TwitchApi(st.twitch_client_id, st.twitch_client_secret)
    data = yaml.safe_load(_eval_file().read_text(encoding="utf-8"))
    known = {r["id"] for r in data.get("rediffs") or []}
    rediffs = list(data.get("rediffs") or [])
    for login in data["chaines"]:
        picked, fallback = 0, []
        for vod in api.archives(login, first=10):
            if picked >= par_chaine:
                break
            if vod.id in known or vod.duration_s < min_heures * 3600:
                continue
            n = len(api.clips(vod, limit=300))
            if n < min_clips:
                fallback.append((n, vod))
                continue
            rediffs.append({"id": vod.id, "chaine": login, "titre": vod.title, "clips": n,
                            "heures": round(vod.duration_s / 3600, 1), "date": vod.created_at.date().isoformat()})
            picked += 1
        for n, vod in sorted(fallback, key=lambda x: -x[0])[: par_chaine - picked]:
            rediffs.append({"id": vod.id, "chaine": login, "titre": vod.title, "clips": n,
                            "heures": round(vod.duration_s / 3600, 1), "date": vod.created_at.date().isoformat()})
            picked += 1
        typer.echo(f"{login} : {picked} rediff(s) ajoutée(s)")
    data["rediffs"] = rediffs
    _eval_file().write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def yt_dlp_errors() -> tuple[type[Exception], ...]:
    import yt_dlp
    return (yt_dlp.utils.DownloadError,)


def _eval_window(cache: Path, r: dict, fen: dict, api_cfg) -> tuple[float, float]:
    """Fenêtre de `duree_h` heures : l'heure la plus clippée par les spectateurs (pas de 15 min), sinon `debut_h`.
    La détection reste aveugle : la fenêtre place seulement la mesure là où la référence existe."""
    from dataclasses import asdict

    from clipfactory.moments.twitch_api import ClipInfo, TwitchApi, group_clips
    span, total = fen.get("duree_h", 1) * 3600, r["heures"] * 3600
    clips_path = cache / "clips.json"
    if not clips_path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        api = TwitchApi(get_settings().twitch_client_id, get_settings().twitch_client_secret)
        clips_path.write_text(json.dumps([asdict(c) for c in api.clips(api.video(str(r["id"])))]))
    groups = group_clips([ClipInfo(**c) for c in json.loads(clips_path.read_text())], api_cfg.fuse.gap_s)
    starts = [s * 900.0 for s in range(int(max(total - span, 0) // 900) + 1)]
    if fen.get("mode") == "plus_clippee" and groups:
        start = max(starts, key=lambda s: sum(s <= g.t < s + span for g in groups))
    else:
        start = min(fen.get("debut_h", 1) * 3600, starts[-1])
    return start, min(start + span, total)


@eval_app.command("lancer")
def eval_run(sans_ia: bool = typer.Option(False, "--sans-ia", help="Signaux seuls (gratuit)"),
             etiquette: str = typer.Option("", "--etiquette", help="Nom du lancement dans le rapport"),
             opus_seul: bool = typer.Option(False, "--opus-seul",
                                            help="Référence : Opus sur le texte seul (la sélection actuelle)")) -> None:
    """Détection en aveugle sur chaque rediff du banc ; rappel, volume, coût, écart au lancement précédent."""
    from dataclasses import asdict
    from datetime import datetime

    import yaml

    from clipfactory.moments.config import load_config
    from clipfactory.moments.detect import Source, detect
    from clipfactory.moments.evaluate import diff, score_vod, summary
    from clipfactory.moments.twitch_api import ClipGroup, ClipInfo, group_clips
    from clipfactory.settings import get_settings
    st = get_settings()
    cfg = load_config(st.config_dir)
    data = yaml.safe_load(_eval_file().read_text(encoding="utf-8"))
    scores = []
    fen = data.get("fenetre") or {}
    for r in data.get("rediffs") or []:
        cache = st.data_dir / "eval" / str(r["id"])
        window = _eval_window(cache, r, fen, api_cfg=cfg) if fen else None
        try:
            det = detect(Source("twitch_vod", str(r["id"])), cache, cfg, blind=True, use_ai=not sans_ia,
                         signals_to_opus=not opus_seul, window=window)
        except yt_dlp_errors() as e:      # rediff réservée aux abonnés, supprimée… : signalée, le banc continue
            typer.echo(f"{r['chaine']:<12} {r['id']}  ignorée : {str(e).splitlines()[0][:120]}")
            continue
        clips_path = cache / "clips.json"
        ref = group_clips([ClipInfo(**c) for c in json.loads(clips_path.read_text())], cfg.fuse.gap_s) \
            if clips_path.exists() else []
        if window:
            ref = [ClipGroup(g.t - window[0], g.count, g.views, g.titles) for g in ref if window[0] <= g.t < window[1]]
        s = score_vod(str(r["id"]), r["chaine"], det, ref)
        scores.append(s)
        rv = "—" if s.recall_views is None else f"{s.recall_views:.0%}"
        typer.echo(f"{r['chaine']:<12} {r['id']}  {s.hours:4.1f} h  rappel {rv:>4}  "
                   f"{s.per_hour:4.1f}/h  pré-cochés {s.prechecked_per_hour:3.1f}/h  IA {s.brain_eur:.2f} €")
    total = summary(scores)
    runs = st.data_dir / "eval" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    previous = sorted(runs.glob("*.json"))
    prev = json.loads(previous[-1].read_text())["total"] if previous else None
    name = datetime.now().strftime("%Y-%m-%d-%H%M") + (f"-{etiquette}" if etiquette else "")
    (runs / f"{name}.json").write_text(json.dumps({"total": total, "rediffs": [asdict(s) for s in scores],
                                                   "sans_ia": sans_ia, "opus_seul": opus_seul}, ensure_ascii=False, indent=2))
    typer.echo(f"\nTotal : {json.dumps(total, ensure_ascii=False)}")
    for line in diff(total, prev):
        typer.echo(f"  {line}")


storage_app = typer.Typer(help="Stockage objet (RustFS en local, R2 en ligne) ; à lancer dans le conteneur api : "
                               "docker compose exec api clip storage …", no_args_is_help=True)
app.add_typer(storage_app, name="storage")


@storage_app.command("init")
def storage_init() -> None:
    """Crée le bucket s'il manque et règle son CORS (service minio-init de Compose)."""
    from clipfactory import blobstore
    from botocore.exceptions import ClientError
    blobstore.ensure_bucket()
    try:
        blobstore.set_cors()
    except ClientError:
        typer.echo("CORS non modifiable avec cette clé : lancer `clip storage cors` avec une clé admin ou coller la "
                   "règle dans Cloudflare", err=True)
    typer.echo(f"bucket {get_settings().s3_bucket} prêt")


@storage_app.command("migrate")
def storage_migrate(dry_run: bool = typer.Option(False, "--dry-run", help="affiche sans rien copier ni modifier"),
                    with_debug: bool = typer.Option(False, "--with-debug", help="copie aussi les vidéos de debug")) -> None:
    """Copie data/videos dans le stockage et convertit les chemins de la base en clés (relançable, data/ intact)."""
    from clipfactory.db.session import session_factory
    from clipfactory.storage_admin import migrate
    with session_factory()() as s:
        r = migrate(s, get_settings().data_dir, dry_run=dry_run, with_debug=with_debug)
    typer.echo(f"{'à copier' if dry_run else 'copiés'} : {r.copied} — déjà présents : {r.skipped} — "
               f"chemins convertis : {r.converted}")
    for key in r.missing:
        typer.echo(f"manquant dans le stockage : {key}", err=True)
    if r.missing:
        raise typer.Exit(1)


@storage_app.command("cors")
def storage_cors() -> None:
    """Applique la règle CORS du bucket (R2) ; sans le droit, affiche le JSON à coller dans Cloudflare."""
    import json

    from botocore.exceptions import ClientError

    from clipfactory import blobstore
    try:
        blobstore.set_cors()
        typer.echo(f"règle CORS appliquée au bucket {get_settings().s3_bucket}")
    except ClientError:
        typer.echo("la clé n'a pas le droit de modifier le bucket : coller cette règle dans Cloudflare "
                   "(R2 > bucket > Settings > CORS policy) :")
        typer.echo(json.dumps(blobstore.CORS_RULES["CORSRules"], indent=2))


@storage_app.command("lifecycle")
def storage_lifecycle(days: int = typer.Option(120, help="âge maximal d'un objet, en jours")) -> None:
    """Filet de sécurité (R2) : supprime les objets de `uploads/` plus vieux que DAYS jours (videos/ : tâche de nettoyage)."""
    from botocore.exceptions import ClientError

    from clipfactory import blobstore
    try:
        blobstore.set_expiration(days)
        typer.echo(f"expiration de uploads/ à {days} jours appliquée au bucket {get_settings().s3_bucket}")
    except ClientError:
        typer.echo(f"la clé n'a pas le droit de modifier le bucket : dans Cloudflare (R2 > bucket > Settings > "
                   f"Object lifecycle rules), ajouter une règle « supprimer les objets du préfixe uploads/ après {days} jours »")


billing_app = typer.Typer(help="Stripe ; à lancer dans le conteneur api : docker compose exec api clip billing …",
                          no_args_is_help=True)
app.add_typer(billing_app, name="billing")


@billing_app.command("portal-setup")
def billing_portal_setup() -> None:
    """Règle le portail client Stripe : formule supérieure immédiate au prorata, formule inférieure et résiliation à
    la fin de la période."""
    from clipfactory import billing
    try:
        conf_id = billing.setup_portal()
    except (billing.BillingUnavailable, billing.BillingError) as e:
        typer.echo(f"impossible de régler le portail : {e}", err=True)
        raise typer.Exit(1)
    typer.echo(f"portail client Stripe réglé ({conf_id}) : formule supérieure immédiate au prorata, formule "
               "inférieure et résiliation à la fin de la période")


@billing_app.command("catalogue")
def billing_catalogue(appliquer: bool = typer.Option(False, "--appliquer", help="applique (sinon : affiche seulement)")) -> None:
    """Met les prix Stripe aux formules et packs de config/landing.yaml (heures de rediff et clips), puis règle le
    portail client. Sans --appliquer : affiche ce qui serait fait."""
    from clipfactory import billing, stripe_catalog
    client = stripe_catalog.StripeClient()
    actions = stripe_catalog.plan(client)
    for action, t, old in actions:
        if action != "description":
            typer.echo(f"  {action:<10} {getattr(t, 'lookup_key', t)}"
                       + (f" (actuel {old['id']}, {(old.get('unit_amount') or 0) / 100:.2f} €)" if old else ""))
    if not appliquer:
        typer.echo("(essai : rien n'est modifié ; ajouter --appliquer)")
        return
    for line in stripe_catalog.apply(client, actions):
        typer.echo(line)
    billing.clear_cache()
    typer.echo(f"portail client réglé ({billing.setup_portal()})")


mail_app = typer.Typer(help="E-mails transactionnels", no_args_is_help=True)
app.add_typer(mail_app, name="mail")


@mail_app.command("preview")
def mail_preview(email: str, locale: str = typer.Option("fr", "--locale", help="fr ou en")) -> None:
    """Envoie un exemplaire de chaque e-mail (données d'exemple, sujet « [Aperçu] ») par la file normale ; écrit
    aussi les HTML dans .superpowers/sdd/emails/. À lancer dans le conteneur api."""
    from clipfactory import mailer, site_links
    from clipfactory.db.session import session_factory
    if locale not in mailer.LOCALES:
        typer.echo("langue : fr ou en", err=True)
        raise typer.Exit(1)
    link = lambda kind, path_args=None, **q: site_links.link(kind, locale, path_args, **q)  # noqa: E731
    samples = {
        "welcome": {"username": "Alex", "link": link("clips", ajouter="1")},
        "verify_email": {"username": "Alex", "link": link("verify", jeton="exemple")},
        "reset_password": {"username": "Alex", "link": link("reset", jeton="exemple")},
        "clips_ready": {"username": "Alex", "title": "Ma rediff du samedi", "count": 6, "link": link("clips"),
                        "settings_link": link("settings", onglet="notifications")},
        "moments_ready": {"username": "Alex", "title": "Ma rediff du samedi", "count": 12,
                          "link": link("moments", {"video_id": 1}),
                          "settings_link": link("settings", onglet="notifications")},
        "low_credits": {"username": "Alex", "remaining": "3 clips et 25 min d'analyse", "quota": "70 clips et 10 h d'analyse", "pack": "0 clip et 0 min d'analyse", "renew_date": "12/11/2026",
                        "link": link("billing")},
        "admin_alert": {"kind": "exemple", "text": "Ceci est un aperçu.", "when": "2026-10-03 03:00 UTC"},
    }
    out = Path(".superpowers/sdd/emails")
    out.mkdir(parents=True, exist_ok=True)
    with session_factory()() as s:
        for name, ctx in samples.items():
            ctx = {**ctx, "subject_prefix": "[Aperçu] "}
            mailer.queue(s, email, name, locale, **ctx)
            mail = mailer.render(name, locale, ctx)
            (out / f"preview-{name}-{locale}.html").write_text(mail.html, encoding="utf-8")
            typer.echo(f"mis en file : {name}")
        s.commit()


gpu_app = typer.Typer(help="Calcul GPU : mode (runpod, local, hybride) et état ; dans le conteneur api",
                      no_args_is_help=True)
app.add_typer(gpu_app, name="gpu")


@gpu_app.command("mode")
def gpu_mode(mode: str | None = typer.Argument(None, help="runpod | local | hybride (sans argument : affiche)")) -> None:
    """Mode GPU : runpod (tout sur RunPod), local (PC seul), hybride (PC d'abord, RunPod en renfort ou secours)."""
    if mode is not None and mode not in GPU_MODES:
        typer.echo("mode inconnu : runpod, local ou hybride", err=True)
        raise typer.Exit(2)
    res = _call("GET", "/admin/gpu") if mode is None else _call("PUT", "/admin/gpu/mode", json={"mode": mode})
    typer.echo(f"mode GPU : {res['mode']}")


@gpu_app.command("status")
def gpu_status() -> None:
    """Mode, tâches GPU prêtes, workers vus, tâches en vol sur RunPod."""
    res = _call("GET", "/admin/gpu")
    typer.echo(f"mode GPU : {res['mode']} (initial : {res['initial_mode']}) — tâches prêtes : {res['ready']} "
               f"(réservées au PC : {res['ready_pc_only']}), en cours sur le PC : {res['running_local']}, RunPod "
               f"{'configuré' if res['runpod_configured'] else 'non configuré'} (au plus {res['max_inflight']})")
    typer.echo(f"PC : {'actif' if res['local_alive'] else 'inactif'}")
    typer.echo(f"PC agent : {'actif' if res.get('agent_alive') else 'inactif'}")   # ligne stable, lue par agent-nuit.sh
    typer.echo("workers vus :" if res["workers"] else "aucun worker distant vu")
    for w in res["workers"]:
        typer.echo(f"  {w['name']:<20} {w['kind']:<7} vu il y a {w['seen_s']} s")
    for j in res["inflight"]:
        typer.echo(f"  tâche {j['task_id']} {j['kind']:<10} RunPod {j['runpod_id']} depuis {j['since_s']} s")


runpod_app = typer.Typer(help="RunPod Serverless ; dans le conteneur api (clé CF_RUNPOD_API_KEY)",
                         no_args_is_help=True)
app.add_typer(runpod_app, name="runpod")


@runpod_app.command("check")
def runpod_check(ping: bool = typer.Option(False, "--ping", help="envoie une tâche de contrôle (démarre une "
                                                                 "machine : quelques centimes)"),
                 warm: bool = typer.Option(False, "--warm", help="avec --ping : charge aussi les modèles (premier "
                                                                 "téléchargement sur le volume réseau)")) -> None:
    """Santé du point d'accès RunPod ; avec --ping, GPU, stockage et modèles vus par une vraie machine."""
    from clipfactory import runpod_api
    client = runpod_api.from_settings()
    if client is None:
        typer.echo("CF_RUNPOD_API_KEY et CF_RUNPOD_ENDPOINT_ID absents (voir docs/runpod.md)", err=True)
        raise typer.Exit(1)
    try:
        h = client.health()
        typer.echo(f"point d'accès {client.endpoint_id} joignable : machines prêtes {h['workers'].get('idle', 0)}, "
                   f"au travail {h['workers'].get('running', 0)} ; travaux en file {h['jobs'].get('inQueue', 0)}, "
                   f"en cours {h['jobs'].get('inProgress', 0)}")
        if not ping:
            return
        typer.echo("tâche de contrôle envoyée (démarrage à froid possible : jusqu'à quelques minutes)…")
        out = client.runsync({"kind": "ping", "warm": warm}, wait_s=300)
    except runpod_api.RunPodUnavailable as e:
        typer.echo(f"RunPod : {e}", err=True)
        raise typer.Exit(1)
    if out.get("status") != "COMPLETED":
        typer.echo(f"contrôle inachevé ({out.get('status')}) : relancer dans une minute (le volume garde les "
                   "modèles déjà téléchargés)", err=True)
        raise typer.Exit(1)
    info = out["output"]["result"]
    typer.echo(f"  GPU : {info.get('gpu') or 'aucun'} (CUDA {'oui' if info.get('cuda') else 'non'})")
    typer.echo(f"  stockage : {'ok' if info.get('storage') else 'injoignable (clé R2 « workers » ?)'}")
    typer.echo(f"  modèles ({info.get('models_dir')}) : {', '.join(info.get('models') or []) or 'aucun'}")
    typer.echo(f"  image : {info.get('revision')} (format {info.get('steps_version')})")
    if not (info.get("cuda") and info.get("storage")):
        raise typer.Exit(1)


def _probe_duration(path: Path) -> float:
    from clipfactory.media import probe
    return probe(path).duration


def _pct(x: float | None) -> str:
    return f"{x * 100:.0f} %" if x is not None else "-"


def _print_bench(r: dict) -> None:
    how = (f"recherche des moments puis {r['passages']} passages ({r['passages_failed']} sans clip ou en échec)"
           if r["mode"] == "choose" else "clip direct")
    typer.echo(f"vidéo {r['video_id']} — {r['state']}{' — ' + r['error'] if r.get('error') else ''} — {how}")
    wall = f"{r['wall_s'] / 60:.1f} min" if r.get("wall_s") is not None else "-"
    search = f" (recherche {r['preanalysis_wall_s'] / 60:.1f} min)" if r.get("preanalysis_wall_s") is not None else ""
    typer.echo(f"source {r['source_min']:.1f} min, {r['credits']} crédits tracés, {r['clips']} clips, durée totale "
               f"{wall}{search}")
    typer.echo(f"  {'étape':<13} {'tâches':>6} {'temps':>9} {'facturé':>9} {'GPU €':>8} {'cerveau €':>9}  machines")
    for st in r["stages"]:
        typer.echo(f"  {st['kind']:<13} {st['tasks']:>6} {st['seconds'] / 60:>7.1f}mn {st['billed_s'] / 60:>7.1f}mn "
                   f"{st['gpu_eur']:>8.4f} {st['brain_eur']:>9.4f}  {', '.join(st['workers']) or '-'}")
    typer.echo(f"coût total {r['total_eur']:.4f} € (GPU {r['gpu_eur']:.4f} €, cerveau {r['brain_eur']:.4f} €)")
    if r.get("preanalysis_eur_per_h") is not None:
        typer.echo(f"  recherche des moments {r['preanalysis_eur']:.4f} € → {r['preanalysis_eur_per_h']:.4f} €/h de "
                   "source")
    if r.get("eur_per_passage_billed") is not None:
        typer.echo(f"  hors recherche {r['clips_eur']:.4f} € → {r['eur_per_passage_billed']:.4f} € par passage facturé "
                   f"({r['billed']})")
    if r.get("eur_per_clip") is not None:
        typer.echo(f"  rendement : {r['eur_per_clip']:.4f} €/clip obtenu")
    for o in r["offers"]:
        detail = " ; ".join(x for x in (
            f"analyse {o['analysis_eur']:.2f} €" if o.get("analysis_eur") is not None else "",
            f"clips {o['clips_eur']:.2f} €" if o.get("clips_eur") is not None else "") if x)
        typer.echo(f"  {o['offer']:<36} formule entièrement consommée : marge {_pct(o['plan_margin'])}"
                   + (f" ({detail})" if detail else ""))
    typer.echo("(facture RunPod réelle, temps de chauffe compris : clip usage --runpod le lendemain)")


@app.command()
def bench(fichier: Path = typer.Argument(..., help="vidéo de référence (dans le conteneur api)"),
          mode: str | None = typer.Option(None, "--mode", help="runpod | local | hybride pendant l'essai "
                                                                "(rétabli à la fin)"),
          compte: str = typer.Option("bench@clipy.fr", "--compte", help="compte technique sans limite (bench…)"),
          profil: str = typer.Option("default", "--profil"),
          intervalle: float = typer.Option(15.0, "--intervalle", help="secondes entre deux relevés"),
          max_heures: float = typer.Option(4.0, "--max-heures")) -> None:
    """Banc d'essai (dans le conteneur api) : FICHIER suit le parcours vendu sur un compte technique sans limite
    (recherche des moments, passages des moments cochés d'office), puis temps par étape, coût de la recherche par
    heure de source, coût par clip et marges de chaque formule."""
    if not fichier.is_file():
        typer.echo(f"fichier introuvable : {fichier}", err=True)
        raise typer.Exit(1)
    if mode is not None and mode not in GPU_MODES:
        typer.echo("mode inconnu : runpod, local ou hybride", err=True)
        raise typer.Exit(2)
    if not compte.strip().lower().startswith("bench"):
        typer.echo("compte technique seulement : adresse bench…@… (jamais un compte réel)", err=True)
        raise typer.Exit(2)
    from clipfactory import blobstore
    duration = _probe_duration(fichier)
    prep = _call("POST", "/admin/bench", json={"email": compte, "filename": fichier.name})
    typer.echo(f"envoi de {fichier.name} ({fichier.stat().st_size / 1e6:.0f} Mo, {duration / 60:.1f} min) dans le "
               "stockage…")
    blobstore.put_file(prep["upload_key"], fichier)
    previous = None
    if mode is not None:
        previous = _call("GET", "/admin/gpu")["mode"]
        _call("PUT", "/admin/gpu/mode", json={"mode": mode})
    try:
        v = _call("POST", "/admin/bench/start", json={"email": compte, "upload_key": prep["upload_key"],
                                                      "duration_s": duration, "profile": profil,
                                                      "title": fichier.name})
        typer.echo(f"vidéo {v['video_id']} en file ({v['credits']} crédits tracés, compte sans limite)")
        deadline = time.monotonic() + max_heures * 3600
        chosen = False
        while True:
            r = _call("GET", f"/admin/bench/{v['video_id']}")
            if r["state"] == "choosing" and not chosen:
                try:
                    c = _call("POST", f"/admin/bench/{v['video_id']}/choose")
                except typer.Exit:
                    _print_bench(r)             # choix refusé (aucun moment coché…) : coût de la recherche
                    raise
                typer.echo(f"moments cochés d'office choisis : {c['created']} passages en file")
                chosen = True
                continue
            if r["finished"]:
                break
            if time.monotonic() > deadline:
                typer.echo(f"pas fini après {max_heures:g} h : clip status {v['video_id']}", err=True)
                raise typer.Exit(1)
            time.sleep(intervalle)
    finally:
        if previous is not None and previous != mode:
            _call("PUT", "/admin/gpu/mode", json={"mode": previous})
            typer.echo(f"mode GPU rétabli : {previous}")
    _print_bench(r)
    if r["state"] != "done" or not r["clips"]:
        raise typer.Exit(1)


youtube_app = typer.Typer(help="Téléchargements YouTube depuis le VPS (cookies et proxy)", no_args_is_help=True)
app.add_typer(youtube_app, name="youtube")


@youtube_app.command("check")
def youtube_check() -> None:
    """Essai réel de YouTube avec les cookies et le proxy de la configuration."""
    from clipfactory import youtube_auth
    if not youtube_auth.enabled():
        typer.echo("aucun cookie YouTube configuré (CF_YOUTUBE_COOKIES_B64) : YouTube reste sur le PC")
        raise typer.Exit(1)
    error = youtube_auth.check()
    if error is not None:
        typer.echo(f"YouTube bloque : {error}\n{youtube_auth.FIX}", err=True)
        raise typer.Exit(1)
    proxy = "avec proxy" if get_settings().youtube_proxy else "sans proxy"
    typer.echo(f"YouTube répond (cookies, {proxy})")


telegram_app = typer.Typer(help="Alertes Telegram (CF_TELEGRAM_BOT_TOKEN, CF_TELEGRAM_CHAT_ID)", no_args_is_help=True)
app.add_typer(telegram_app, name="telegram")


@telegram_app.command("chat-id")
def telegram_chat_id() -> None:
    """Identifiants des discussions qui ont écrit au bot (envoyer d'abord un message au bot)."""
    import httpx
    token = get_settings().telegram_bot_token
    if not token:
        typer.echo("CF_TELEGRAM_BOT_TOKEN vide", err=True)
        raise typer.Exit(1)
    updates = httpx.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=10).json().get("result", [])
    chats = {u["message"]["chat"]["id"]: u["message"]["chat"].get("first_name", "") for u in updates if "message" in u}
    if not chats:
        typer.echo("aucun message reçu : écrire « /start » au bot puis relancer", err=True)
        raise typer.Exit(1)
    for cid, name in chats.items():
        typer.echo(f"{cid}  {name}")


@telegram_app.command("test")
def telegram_test() -> None:
    """Envoie un message d'essai."""
    from clipfactory.alerts import telegram
    if not telegram("✅ Clipy — les alertes Telegram fonctionnent."):
        typer.echo("échec : vérifier CF_TELEGRAM_BOT_TOKEN et CF_TELEGRAM_CHAT_ID", err=True)
        raise typer.Exit(1)
    typer.echo("message envoyé")


stats_app = typer.Typer(help="Indicateurs de pilotage du choix des clips ; dans le conteneur api", no_args_is_help=True)
app.add_typer(stats_app, name="stats")


@stats_app.command("show")
def stats_show(depuis: int = typer.Option(30, "--depuis", help="période, en jours"),
               as_json: bool = typer.Option(False, "--json", help="sortie JSON")) -> None:
    """Moments ratés (A), mauvais moments (B), mauvaises coupes (C), par version de l'algorithme."""
    from datetime import datetime, timedelta, timezone

    from clipfactory import stats
    from clipfactory.db.session import session_factory
    with session_factory()() as s:
        res = stats.compute(s, datetime.now(timezone.utc) - timedelta(days=depuis))
    typer.echo(stats.render_json(res) if as_json else stats.render_text(res))


def _set_excluded(email: str, value: bool) -> None:
    from sqlalchemy import update

    from clipfactory.db.models import AppUser
    from clipfactory.db.session import session_factory
    with session_factory()() as s:
        n = s.execute(update(AppUser).where(AppUser.email == email.strip().lower())
                      .values(exclude_from_stats=value)).rowcount
        s.commit()
    if not n:
        typer.echo(f"aucun compte {email}", err=True)
        raise typer.Exit(1)
    typer.echo(f"{email} : {'exclu des' if value else 'compté dans les'} indicateurs")


@stats_app.command("exclude")
def stats_exclude(email: str) -> None:
    """Écarte un compte des indicateurs (compte de test)."""
    _set_excluded(email, True)


@stats_app.command("include")
def stats_include(email: str) -> None:
    """Remet un compte dans les indicateurs."""
    _set_excluded(email, False)


affilie_app = typer.Typer(help="Affiliation : affiliés, clients rattachés, commissions et versements", no_args_is_help=True)
app.add_typer(affilie_app, name="affilie")


def _eur(cents: int) -> str:
    return f"{cents / 100:.2f} €".replace(".", ",")


def _affilie_ligne(a: dict) -> str:
    duree = "à vie" if a["months"] is None else f"{a['months']} mois"
    code = f"code {a['code']} (-{a['discount_percent']} %)" if a["code"] else "sans code"
    return (f"{a['slug']:<16} {a['email']:<30} {a['rate']} % {duree:<8} {code:<22} {a['payout_mode']:<6} "
            f"{a['status']:<6} clics {a['clicks']}  inscrits {a['signups']}  payants {a['paying']}  "
            f"garantie {_eur(a['pending_cents'])}  dû {_eur(a['due_cents'])}  versé {_eur(a['paid_cents'])}")


@affilie_app.command("creer")
def affilie_creer(email: str = typer.Argument(..., help="compte Clipy de l'affilié"),
                  slug: str = typer.Argument(..., help="identifiant du lien : clipy.fr/?ref=<slug>"),
                  code: str | None = typer.Option(None, "--code", help="code promo (défaut : le slug en majuscules)"),
                  taux: int = typer.Option(25, "--taux", help="commission, en % de chaque paiement"),
                  mois: int = typer.Option(12, "--mois", help="durée de la commission par client (0 : à vie)"),
                  reduction: int = typer.Option(20, "--reduction", help="réduction du client, en % (0 : pas de code)"),
                  reduction_mois: int = typer.Option(1, "--reduction-mois", help="durée de la réduction"),
                  manuel: bool = typer.Option(False, "--manuel", help="versements à la main (sinon Stripe Connect)"),
                  note: str | None = typer.Option(None, "--note")) -> None:
    """Crée un affilié (et son code promo chez Stripe)."""
    a = _call("POST", "/admin/affiliates", json={
        "email": email, "slug": slug, "code": code, "rate": taux, "months": mois or None,
        "discount_percent": reduction, "discount_months": reduction_mois,
        "payout_mode": "manual" if manuel else "auto", "note": note})
    typer.echo(_affilie_ligne(a))


@affilie_app.command("liste")
def affilie_liste() -> None:
    """Tous les affiliés, leurs chiffres et ce qui leur est dû."""
    rows = _call("GET", "/admin/affiliates")
    for a in rows:
        typer.echo(_affilie_ligne(a))
    if not rows:
        typer.echo("aucun affilié")


@affilie_app.command("voir")
def affilie_voir(slug: str) -> None:
    """Détail d'un affilié : clients rattachés, commissions, versements."""
    a = _call("GET", f"/admin/affiliates/{quote(slug)}")
    typer.echo(_affilie_ligne(a))
    if a["stripe_account_id"]:
        typer.echo(f"compte Stripe Connect : {a['stripe_account_id']}")
    if a["note"]:
        typer.echo(f"note : {a['note']}")
    typer.echo(f"\nclients rattachés ({len(a['referrals'])})")
    for r in a["referrals"]:
        paye = f"1er paiement {r['first_paid_at'][:10]}" if r["first_paid_at"] else "pas encore payé"
        typer.echo(f"  {r['date'][:10]}  {r['email']:<30} {r['source']:<7} {paye}")
    typer.echo(f"\ncommissions ({len(a['commissions'])})")
    for c in a["commissions"]:
        etat = "versée" if c["paid"] else f"payable le {c['available_at'][:10]}"
        typer.echo(f"  {c['date'][:10]}  {c['kind']:<7} sur {_eur(c['base_cents']):>10}  {_eur(c['amount_cents']):>9}  "
                   f"{etat}")
    typer.echo(f"\nversements ({len(a['payouts'])})")
    for p in a["payouts"]:
        typer.echo(f"  {p['date'][:10]}  {p['mode']:<6} {_eur(p['amount_cents']):>10}  {p['reference'] or ''}")


@affilie_app.command("modifier")
def affilie_modifier(slug: str,
                     taux: int | None = typer.Option(None, "--taux"),
                     mois: int | None = typer.Option(None, "--mois", help="0 : à vie"),
                     mode: str | None = typer.Option(None, "--mode", help="auto ou manual"),
                     statut: str | None = typer.Option(None, "--statut", help="active ou paused"),
                     note: str | None = typer.Option(None, "--note")) -> None:
    """Change le taux, la durée, le mode de versement, le statut ou la note (s'applique aux paiements à venir)."""
    body = {"rate": taux, "payout_mode": mode, "status": statut, "note": note}
    if mois == 0:
        body["lifetime"] = True
    elif mois is not None:
        body["months"] = mois
    typer.echo(_affilie_ligne(_call("PATCH", f"/admin/affiliates/{quote(slug)}", json=body)))


@affilie_app.command("rattacher")
def affilie_rattacher(email: str = typer.Argument(..., help="compte du client"),
                      slug: str = typer.Argument(..., help="affilié")) -> None:
    """Rattache un client à un affilié (écrase un rattachement existant ; commissions sur ses paiements à venir)."""
    res = _call("POST", "/admin/affiliates/attach", json={"email": email, "slug": slug})
    typer.echo(f"{res['email']} rattaché à {res['slug']}")


@affilie_app.command("detacher")
def affilie_detacher(email: str) -> None:
    """Retire le rattachement d'un client (les commissions déjà enregistrées restent)."""
    res = _call("POST", "/admin/affiliates/attach", json={"email": email, "slug": None})
    typer.echo(f"{res['email']} : {'détaché' if res['detached'] else 'rattaché à personne'}")


@affilie_app.command("payer")
def affilie_payer(slug: str | None = typer.Argument(None, help="affilié payé à la main (absent avec --auto)"),
                  reference: str | None = typer.Option(None, "--reference", help="référence du virement"),
                  auto: bool = typer.Option(False, "--auto", help="lance les virements Stripe Connect maintenant")) -> None:
    """Versement manuel (tu as viré le dû : il est marqué versé) ou virements automatiques immédiats."""
    if auto:
        res = _call("POST", "/admin/affiliates/payouts/auto")
        for p in res["payouts"]:
            typer.echo(f"versé {_eur(p['amount_cents'])} (versement {p['id']})")
        for e in res["errors"]:
            typer.echo(f"échec : {e}", err=True)
        if not res["payouts"] and not res["errors"]:
            typer.echo("rien à verser automatiquement")
        if res["errors"]:
            raise typer.Exit(1)
        return
    if not slug:
        typer.echo("donner l'affilié, ou --auto", err=True)
        raise typer.Exit(2)
    res = _call("POST", f"/admin/affiliates/{quote(slug)}/pay", json={"reference": reference})
    if res["payout"] is None:
        typer.echo(f"rien de payable pour {slug} (garantie {_eur(res['pending_cents'])})")
        return
    typer.echo(f"{slug} : {_eur(res['payout']['amount_cents'])} marqués versés")


tiktok_app = typer.Typer(help="Publication sur TikTok : accès à la fonction et clé des jetons ; dans le conteneur api",
                         no_args_is_help=True)
app.add_typer(tiktok_app, name="tiktok")


@tiktok_app.command("acces")
def tiktok_access(ajouter: list[str] = typer.Option([], "--ajouter", help="e-mail ou pseudo d'un compte autorisé"),
                  retirer: list[str] = typer.Option([], "--retirer", help="e-mail ou pseudo à retirer"),
                  tous: bool = typer.Option(False, "--tous", help="ouvrir à tout le monde (après l'audit TikTok)"),
                  personne: bool = typer.Option(False, "--personne", help="fermer à tout le monde")) -> None:
    """Qui voit la publication sur TikTok (sans argument : affiche). Avant l'audit : comptes de test seulement."""
    from sqlalchemy import or_, select

    from clipfactory import social
    from clipfactory.db.models import AppUser
    from clipfactory.db.session import session_factory

    def find(s, who: str) -> AppUser:
        w = who.strip().lower().lstrip("@")
        user = s.scalar(select(AppUser).where(or_(AppUser.email == w, AppUser.username == w)))
        if user is None:
            typer.echo(f"compte introuvable : {who}", err=True)
            raise typer.Exit(1)
        return user

    with session_factory()() as s:
        value = social.get_access(s)
        if tous or personne:
            value = "all" if tous else ""
        elif ajouter or retirer:
            ids = social.access_ids(value) if value != "all" else set()
            ids |= {find(s, w).id for w in ajouter}
            ids -= {find(s, w).id for w in retirer}
            value = ",".join(str(i) for i in sorted(ids))
        if tous or personne or ajouter or retirer:
            social.set_access(s, value)
            s.commit()
        if value == "all":
            typer.echo("publication sur TikTok : ouverte à tout le monde")
            return
        ids = social.access_ids(value)
        users = s.scalars(select(AppUser).where(AppUser.id.in_(ids))).all() if ids else []
        typer.echo("publication sur TikTok : " + (", ".join(f"@{u.username} ({u.email})" for u in users)
                                                 if users else "personne"))


@tiktok_app.command("cle")
def tiktok_key() -> None:
    """Nouvelle clé de chiffrement des jetons (CF_TOKEN_KEY) ; la changer oblige à reconnecter les comptes."""
    from clipfactory.secretbox import new_key
    typer.echo(new_key())
