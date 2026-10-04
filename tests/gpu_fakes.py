"""Doublures du calcul distant : fausses étapes GPU (et, tâche 8, faux RunPod). Aucun réseau."""
from clipfactory.pipeline.steps import Step


def install_fake_steps(monkeypatch, *, inputs_error=None, apply_error=None, compute=None, immediate=None):
    """Remplace les étapes GPU par une étape simulée ; renvoie le journal des résultats appliqués.

    `immediate` : types (valeurs str) dont `build_inputs` rend un résultat immédiat, sans calcul GPU."""
    from clipfactory import gpu_jobs
    from clipfactory.pipeline import steps
    applied = []

    def build_inputs(s, task):
        if inputs_error is not None:
            raise inputs_error
        if immediate and task.kind in immediate:
            return {"immediate": {"now": task.id}}
        return {"task": task.id, "kind": task.kind}

    def default_compute(inputs, ws):
        return {"seen": inputs["task"]}

    def apply_result(s, task, result):
        if apply_error is not None:
            raise apply_error
        applied.append((task.id, result))

    fake = Step(build_inputs, compute or default_compute, apply_result)
    monkeypatch.setattr(gpu_jobs, "step", lambda kind: fake)
    monkeypatch.setattr(steps, "step", lambda kind: fake)
    return applied
