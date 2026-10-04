"""Avancement réel des étapes longues (E3 phase 2) : `progress.report` limite les envois et ne fait jamais échouer
une tâche."""
from clipfactory import progress


def _clock(monkeypatch, start=1000.0):
    now = [start]
    monkeypatch.setattr(progress.time, "monotonic", lambda: now[0])
    return now


def test_report_is_throttled_but_100_always_goes(monkeypatch):
    now = _clock(monkeypatch)
    sent = []
    progress.use(sent.append)
    try:
        progress.report("render", 10)
        now[0] += 1
        progress.report("render", 20)                    # moins de 5 s : retenu
        now[0] += 1
        progress.report("render", 100)                   # fin : toujours envoyée
        now[0] += 5
        progress.report("check", 30)
        assert progress.last()["step"] == "check"
    finally:
        progress.use(None)
    assert [(p["step"], p["pct"]) for p in sent] == [("render", 10), ("render", 100), ("check", 30)]
    assert "at" in sent[0] and progress.last() is None       # destinataire retiré : tâche suivante vierge


def test_failing_sink_never_raises_and_no_sink_is_a_no_op(monkeypatch):
    _clock(monkeypatch)
    progress.use(lambda p: 1 / 0)
    try:
        progress.report("render", 50)
    finally:
        progress.use(None)
    progress.report("render", 60)                        # sans destinataire : rien


def test_task_progress_is_cleared_when_the_task_starts_and_ends(session, video):
    from clipfactory.db.models import Task, TaskKind, TaskState
    from clipfactory.queue import claim, complete
    t = Task(kind=TaskKind.TRANSCRIBE, video_id=video.id, payload={}, progress={"step": "x", "pct": 5, "at": "t"})
    session.add(t)
    session.commit()
    task = claim(session, [TaskKind.TRANSCRIBE], 60)
    assert task.progress is None
    task.progress = {"step": "transcribe", "pct": 40, "at": "t"}
    complete(session, task, 1000)
    assert task.progress is None and task.state == TaskState.DONE
