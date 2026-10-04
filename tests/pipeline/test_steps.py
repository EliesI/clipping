"""Étapes GPU en trois temps : registre, copie JSON des entrées et résultats, calcul dans un dossier jetable."""
import numpy as np
import pytest

from clipfactory.db.models import GPU_KINDS, TaskKind
from clipfactory.pipeline import steps
from clipfactory.settings import get_settings


def test_every_gpu_kind_has_its_three_parts():
    # INGEST_REMOTE et PREANALYZE sont découpés à la tâche 4b
    assert set(steps.STEP_MODULES) == GPU_KINDS - {TaskKind.INGEST_REMOTE, TaskKind.PREANALYZE}
    for kind in (TaskKind.TRANSCRIBE, TaskKind.REFINE, TaskKind.ANALYZE, TaskKind.RENDER, TaskKind.QA):
        st = steps.step(kind)
        assert callable(st.build_inputs) and callable(st.compute) and callable(st.apply_result)
    assert steps.step("refine") is steps.step(TaskKind.REFINE)        # même cache, nom ou type
    assert steps.STEPS_VERSION == 1


def test_roundtrip_is_a_json_copy():
    data = {"t": (1.5, 2), "x": 0.1 + 0.2, "s": "é"}
    out = steps.roundtrip(data)
    assert out == {"t": [1.5, 2], "x": 0.1 + 0.2, "s": "é"} and out is not data   # flottants exacts
    with pytest.raises(TypeError):
        steps.roundtrip({"v": np.float32(1.0)})                         # valeur qu'aucun JSON ne transporte


def test_run_local_passes_json_copies_through_a_workspace(store, session, video):
    from clipfactory.queue import enqueue
    seen = {}

    def build_inputs(s, task):
        return {"bornes": (1.0, 2.0), "task": task.id}

    def compute(inputs, ws, factor=1):
        seen["inputs"], seen["dir"] = inputs, ws.dir
        assert ws.dir.is_dir()
        return {"value": inputs["bornes"][1] * factor}

    def apply_result(s, task, result):
        seen["result"] = result

    task = enqueue(session, TaskKind.REFINE, video_id=video.id)
    steps.run_local(session, task, build_inputs, compute, apply_result, factor=3)
    assert seen["inputs"] == {"bornes": [1.0, 2.0], "task": task.id}    # tuple → liste, comme par l'API
    assert seen["result"] == {"value": 6.0}
    assert not seen["dir"].exists()                                      # dossier de travail supprimé


def test_immediate_result_skips_the_computation(store, session, video):
    from clipfactory.queue import enqueue
    seen = {}

    def compute(inputs, ws):
        raise AssertionError("calcul lancé")

    task = enqueue(session, TaskKind.REFINE, video_id=video.id)
    steps.run_local(session, task, lambda s, t: {"immediate": {"start_s": 1.0}}, compute,
                    lambda s, t, r: seen.setdefault("result", r))
    assert seen["result"] == {"start_s": 1.0}
    assert steps.compute_job("refine", {"immediate": {"start_s": 2.0}}, task_id=1) == {"start_s": 2.0}


def test_compute_job_needs_no_database(store, monkeypatch):
    fake = steps.Step(lambda s, t: {}, lambda inputs, ws: {"dir": str(ws.dir), "x": inputs["x"]},
                      lambda s, t, r: None)
    monkeypatch.setattr(steps, "step", lambda kind: fake)
    out = steps.compute_job("render", {"x": 4}, task_id=77)
    assert out["x"] == 4 and out["dir"].startswith(str(get_settings().work_dir / "77-"))


def test_refine_of_a_passage_is_immediate(session, video):
    from clipfactory.db.models import Clip, Moment, Task
    from clipfactory.pipeline import refine
    video.fps, video.duration_s, video.passage = 25.0, 60.0, True
    m = Moment(video_id=video.id, start_s=10.01, end_s=40.03, score=5, hook="", reason="", title_idea="t", flags=[],
               selected=True, prompt_version="x")
    c = Clip(video_id=video.id, moment=m, start_s=10.01, end_s=40.03)
    session.add_all([m, c])
    session.flush()
    t = Task(kind="refine", clip_id=c.id)
    session.add(t)
    session.flush()
    inputs = refine.build_inputs(session, t)
    assert inputs == {"immediate": {"start_s": 10.0, "end_s": 40.04}}   # bornes alignées sur les images
    refine.refine(session, t)
    assert (c.start_s, c.end_s) == (10.0, 40.04)


def test_analyze_inputs_and_result_keep_a_manual_cam_box(session, video):
    from clipfactory.db.models import Clip, Moment, Task
    from clipfactory.pipeline.analyze import handler
    video.width, video.height, video.fps, video.fps_str = 1920, 1080, 25.0, "25/1"
    m = Moment(video_id=video.id, start_s=10.0, end_s=40.0, score=5, hook="", reason="", title_idea="t", flags=[],
               selected=True, prompt_version="x")
    c = Clip(video_id=video.id, moment=m, start_s=10.0, end_s=40.0)
    session.add_all([m, c])
    session.flush()
    t = Task(kind="analyze", clip_id=c.id)
    session.add(t)
    session.flush()
    inputs = steps.roundtrip(handler.build_inputs(session, t))
    assert (inputs["start"], inputs["end"], inputs["cam_box"]) == (10.0, 40.0, None)
    assert inputs["framing"]["analysis_w"] > 0                          # réglages du serveur transmis
    handler.apply_result(session, t, {"plan_path": "p.json", "plan_version": "3", "cam_box": []})
    assert (c.plan_path, c.plan_version, video.cam_box) == ("p.json", "3", [])
    video.cam_box = [1, 2, 3, 4]                                        # corrigée à la main pendant le calcul
    handler.apply_result(session, t, {"plan_path": "p.json", "plan_version": "3", "cam_box": []})
    assert video.cam_box == [1, 2, 3, 4]
