"""`python -m clipfactory.agent lancer [--sans-publier]` : lance une passe ; `etat` : passe en cours ou dernière."""
import json

import typer
from sqlalchemy import select

from clipfactory.db.models import AgentRun

app = typer.Typer(help="Agent du compte Clipy.fr", no_args_is_help=True)


def _session():
    from clipfactory.db.session import session_factory
    return session_factory()()


@app.command()
def lancer(sans_publier: bool = typer.Option(False, "--sans-publier", help="essai : rien n'est publié")) -> None:
    """Découvre les rediffusions et lance une passe (avancée ensuite par le worker-io)."""
    from clipfactory.agent.run import AgentBusy, start
    from clipfactory.queue import utcnow
    with _session() as s:
        try:
            run = start(s, utcnow(), dry_run=sans_publier)
        except AgentBusy as e:
            typer.echo(str(e), err=True)
            raise typer.Exit(1) from None
        typer.echo(f"passe {run.id} lancée ({run.state}), échéance {run.deadline_at.isoformat()}")
        typer.echo(json.dumps(run.summary, ensure_ascii=False))


@app.command()
def etat() -> None:
    """Passe active, sinon la dernière : état et résumé."""
    with _session() as s:
        run = s.scalar(select(AgentRun).where(AgentRun.state.in_(("analyzing", "scheduling")))
                       .order_by(AgentRun.id.desc())) or s.scalar(select(AgentRun).order_by(AgentRun.id.desc()))
        if run is None:
            typer.echo("aucune passe")
            return
        typer.echo(f"passe {run.id} : {run.state}{' (essai)' if run.dry_run else ''}")
        typer.echo(f"lancée {run.started_at.isoformat()} · échéance {run.deadline_at.isoformat()}"
                   + (f" · finie {run.finished_at.isoformat()}" if run.finished_at else ""))
        if run.error:
            typer.echo(f"erreur : {run.error}")
        typer.echo(json.dumps(run.summary or {}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    app()
