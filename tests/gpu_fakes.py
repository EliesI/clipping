"""Doublures du calcul distant : fausses étapes GPU et faux RunPod. Aucun réseau."""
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


class FakeRunPod:
    """Point d'accès RunPod simulé. `execute=True` : le travail est calculé par le vrai handler de l'image GPU au
    premier `status` (comme une machine RunPod) ; sinon le test le termine avec `finish`."""

    def __init__(self, execute: bool = False):
        self.execute = execute
        self.endpoint_id = "ep-test"
        self.jobs: dict[str, dict] = {}
        self.cancelled: list[str] = []
        self.down = False
        self.billing_records: list[dict] = []
        self.ping_result: dict = {"cuda": True, "gpu": "NVIDIA L4", "storage": True, "models": ["yolo11n.pt"],
                                  "models_dir": "/runpod-volume/models", "revision": "abc", "steps_version": 1}

    def _check(self):
        from clipfactory.runpod_api import RunPodUnavailable
        if self.down:
            raise RunPodUnavailable("RunPod injoignable (simulé)")

    def run(self, payload: dict, execution_timeout_s: int) -> str:
        self._check()
        job_id = f"rp-{len(self.jobs) + 1}"
        self.jobs[job_id] = {"payload": payload, "status": "IN_QUEUE", "timeout_s": execution_timeout_s}
        return job_id

    def finish(self, job_id: str, output: dict | None, execution_ms: int = 1000, status: str = "COMPLETED"):
        self.jobs[job_id].update(status=status, output=output, executionTime=execution_ms)

    def status(self, job_id: str) -> dict:
        from clipfactory.runpod_api import RunPodNotFound
        self._check()
        job = self.jobs.get(job_id)
        if job is None:
            raise RunPodNotFound(job_id)
        if self.execute and job["status"] == "IN_QUEUE":
            from clipfactory.workers.runpod_handler import handler
            self.finish(job_id, handler({"input": job["payload"]}), execution_ms=1500)
        return {"id": job_id, **{k: job[k] for k in ("status", "output", "executionTime", "error") if k in job}}

    def cancel(self, job_id: str) -> None:
        self.cancelled.append(job_id)

    def health(self) -> dict:
        self._check()
        return {"jobs": {"inQueue": 0, "inProgress": 0, "completed": 3, "failed": 0},
                "workers": {"idle": 1, "running": 0}}

    def runsync(self, payload: dict, wait_s: int = 120) -> dict:
        self._check()
        return {"status": "COMPLETED", "output": {"ok": True, "result": self.ping_result}}

    def billing(self, start, end) -> list[dict]:
        self._check()
        return list(self.billing_records)
