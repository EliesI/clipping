"""`python -m clipfactory.agent lancer` : lance une passe (rend la main aussitôt, la passe vit dans le worker-io) ;
`arreter` (ou `stop`) : l'arrête proprement ; `etat` : passe en cours ou dernière, rediffusions suivies."""
import json

import typer
from sqlalchemy import select

from clipfactory.db.models import AgentRun, AgentVod

app = typer.Typer(help="Agent du compte Clipy.fr", no_args_is_help=True)


def _session():
    from clipfactory.db.session import session_factory
    return session_factory()()


@app.command()
def lancer(sans_publier: bool = typer.Option(False, "--sans-publier", hidden=True,
                                             help="sans effet : l'agent ne publie plus rien")) -> None:
    """Découvre les rediffusions et lance une passe (avancée ensuite par le worker-io)."""
    del sans_publier            # accepté pour les anciens appels de scripts/agent-nuit.sh
    from clipfactory.agent.run import AgentBusy, start
    from clipfactory.queue import utcnow
    with _session() as s:
        try:
            run = start(s, utcnow())
        except AgentBusy as e:
            typer.echo(str(e), err=True)
            raise typer.Exit(1) from None
        typer.echo(f"passe {run.id} lancée ({run.state}), échéance {_at(run.deadline_at)}")
        typer.echo(json.dumps(run.summary, ensure_ascii=False))


def _at(at) -> str:
    return at.isoformat() if at else "aucune (arrêt : python -m clipfactory.agent arreter)"


@app.command("arreter")
def arreter() -> None:
    """Arrête la passe en cours : tranches finies choisies, tâches closes, tranches en cours reprises à la passe
    suivante, récapitulatif. Sans passe en cours : sans effet."""
    from clipfactory.agent.recap import recap
    from clipfactory.agent.run import stop
    from clipfactory.agent import config
    from clipfactory.queue import utcnow
    with _session() as s:
        cfg = config.load()
        run = stop(s, utcnow(), cfg=cfg)
        if run is None:
            typer.echo("aucune passe en cours")
            return
        typer.echo(recap(run, cfg))


app.command("stop", hidden=True)(arreter)


@app.command()
def etat() -> None:
    """Passe active, sinon la dernière : état et résumé."""
    with _session() as s:
        run = s.scalar(select(AgentRun).where(AgentRun.state.in_(("analyzing", "scheduling")))
                       .order_by(AgentRun.id.desc())) or s.scalar(select(AgentRun).order_by(AgentRun.id.desc()))
        if run is None:
            typer.echo("aucune passe")
            return
        typer.echo(f"passe {run.id} : {run.state}")
        typer.echo(f"lancée {run.started_at.isoformat()} · échéance {_at(run.deadline_at)}"
                   + (f" · finie {run.finished_at.isoformat()}" if run.finished_at else ""))
        if run.error:
            typer.echo(f"erreur : {run.error}")
        typer.echo(json.dumps(run.summary or {}, ensure_ascii=False, indent=2))
        for v in s.scalars(select(AgentVod).where(AgentVod.done.is_(False)).order_by(AgentVod.streamer, AgentVod.id)):
            typer.echo(f"{v.streamer} · {v.title} : {v.cursor_s / 3600:.1f} h / {v.span_end_s / 3600:.1f} h"
                       + (" (tranche en cours)" if v.chunk_video_id else ""))


if __name__ == "__main__":
    app()
