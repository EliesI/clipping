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


def test_whisper_reports_increasing_progress_up_to_100(monkeypatch):
    from types import SimpleNamespace as NS

    from clipfactory.pipeline import transcribe

    class Model:
        def transcribe(self, audio, **kw):
            segs = [NS(start=a, end=b, text="x", words=[]) for a, b in ((0, 10), (10, 20), (20, 30))]
            return iter(segs), NS(language="fr", duration=30.0)

    monkeypatch.setattr(transcribe, "whisper_model", lambda name: Model())
    monkeypatch.setattr(progress, "MIN_INTERVAL_S", 0.0)
    sent = []
    progress.use(sent.append)
    try:
        transcribe.whisper_transcript(None)
    finally:
        progress.use(None)
    pcts = [p["pct"] for p in sent if p["step"] == "transcribe"]
    assert pcts == sorted(pcts) and pcts[-1] == 100 and len(pcts) >= 3


def test_progress_job_stamps_server_time_and_rejects_bad_data(sf, video):
    """L'horloge de la machine de calcul (PC sous WSL, après une veille) ne fait pas foi : `at` est posé par le
    serveur ; une donnée mal formée est ignorée."""
    from datetime import datetime, timezone

    from clipfactory.db.models import Task, TaskKind, TaskState
    from clipfactory.gpu_jobs import progress_job
    with sf() as s:
        t = Task(kind=TaskKind.RENDER, video_id=video.id, payload={}, state=TaskState.RUNNING, attempts=1)
        s.add(t)
        s.commit()
        tid = t.id
    assert progress_job(sf, tid, 1, {"step": "render", "pct": 40, "at": "2001-01-01T00:00:00+00:00"})
    with sf() as s:
        p = s.get(Task, tid).progress
    assert p["pct"] == 40 and (datetime.now(timezone.utc) - datetime.fromisoformat(p["at"])).total_seconds() < 5
    for bad in ({"step": "render", "pct": "x"}, {"step": "render", "pct": 140}, {"step": 3, "pct": 5}, {"pct": 5}):
        assert not progress_job(sf, tid, 1, bad)
    with sf() as s:
        assert s.get(Task, tid).progress["pct"] == 40


def test_runpod_sink_never_sends_100(monkeypatch):
    """Sur RunPod, l'envoi est asynchrone : un 100 % parti juste avant le résultat pourrait le remplacer."""
    import sys
    from types import SimpleNamespace as NS

    from clipfactory.workers import runpod_handler
    sent = []
    monkeypatch.setitem(sys.modules, "runpod", NS(serverless=NS(progress_update=lambda job, p: sent.append(p["pct"]))))
    monkeypatch.setattr(progress, "MIN_INTERVAL_S", 0.0)

    def fake_execute(payload):
        progress.report("render", 50)
        progress.report("render", 100)
        return {"ok": True, "result": {}}
    monkeypatch.setattr(runpod_handler, "execute", fake_execute)
    runpod_handler.handler({"id": "j", "input": {"kind": "render"}})
    assert sent == [50]
