"""Commande `clip` : passe par l'API (docker compose exec api clip …)."""
import shutil
from collections import defaultdict
from pathlib import Path

import httpx
import typer

from clipfactory.settings import get_settings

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
