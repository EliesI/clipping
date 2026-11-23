"""Client HTTP de RunPod Serverless (point d'accès de l'image clipy-gpu) et de sa facturation. Seul module qui parle
à RunPod ; les tests lui donnent un transport simulé (aucun réseau)."""
from datetime import datetime, timezone
from typing import Any

import httpx

from clipfactory.settings import get_settings


class RunPodUnavailable(Exception):
    """RunPod injoignable, en erreur, ou clé refusée : réessayer plus tard."""


class RunPodNotFound(Exception):
    """Travail inconnu de RunPod (résultat expiré après 30 min, ou jamais reçu)."""


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class RunPodClient:
    def __init__(self, api_key: str, endpoint_id: str, api_url: str = "https://api.runpod.ai/v2",
                 rest_url: str = "https://api.runpod.io/v2", transport: httpx.BaseTransport | None = None):
        self.endpoint_id = endpoint_id
        headers = {"Authorization": f"Bearer {api_key}"}
        self.http = httpx.Client(base_url=f"{api_url.rstrip('/')}/{endpoint_id}", headers=headers, timeout=30,
                                 transport=transport)
        self.rest = httpx.Client(base_url=rest_url, headers=headers, timeout=30, transport=transport)

    def _req(self, client: httpx.Client, method: str, path: str, **kwargs) -> Any:
        try:
            r = client.request(method, path, **kwargs)
        except httpx.HTTPError as e:
            raise RunPodUnavailable(f"RunPod injoignable : {e}") from e
        if r.status_code == 404:
            raise RunPodNotFound(path)
        if r.status_code in (401, 403):
            raise RunPodUnavailable(f"clé RunPod refusée ({r.status_code})")
        if r.status_code >= 400:
            raise RunPodUnavailable(f"RunPod {r.status_code} : {r.text[:300]}")
        return r.json()

    def run(self, payload: dict, execution_timeout_s: int) -> str:
        body = {"input": payload, "policy": {"executionTimeout": execution_timeout_s * 1000,
                                             "ttl": (execution_timeout_s + 3600) * 1000}}
        return self._req(self.http, "POST", "/run", json=body)["id"]

    def runsync(self, payload: dict, wait_s: int = 120) -> dict:
        return self._req(self.http, "POST", "/runsync", params={"wait": wait_s * 1000}, json={"input": payload},
                         timeout=wait_s + 30)

    def status(self, job_id: str) -> dict:
        return self._req(self.http, "GET", f"/status/{job_id}")

    def cancel(self, job_id: str) -> None:
        self._req(self.http, "POST", f"/cancel/{job_id}")

    def health(self) -> dict:
        return self._req(self.http, "GET", "/health")

    def endpoint(self) -> dict:
        """Configuration du point d'accès (API v2 : image, variables d'environnement… en ligne, plus de template)."""
        return self._req(self.rest, "GET", f"/serverless/{self.endpoint_id}")

    def release(self, image: str) -> dict:
        """Nouvelle version du point d'accès sur `image` (même effet que « New Release » de la console : les machines
        en cours finissent leur tâche, les suivantes démarrent sur la nouvelle image) ; renvoie la config à jour."""
        if self.endpoint().get("image") != image:
            self._req(self.rest, "PATCH", f"/serverless/{self.endpoint_id}", json={"image": image})
        return self.endpoint()

    def billing(self, start: datetime, end: datetime) -> list[dict]:
        """Facture Serverless par jour, tous points d'accès du compte (montants en dollars) ; l'appelant filtre sur
        `serverlessId`. `endTime` est exclu."""
        params = {"bucketSize": "day", "startTime": _iso(start), "endTime": _iso(end)}
        return self._req(self.rest, "GET", "/billing/serverless", params=params).get("records") or []


def from_settings() -> RunPodClient | None:
    s = get_settings()
    if not (s.runpod_api_key and s.runpod_endpoint_id):
        return None
    return RunPodClient(s.runpod_api_key, s.runpod_endpoint_id, s.runpod_api_url, s.runpod_rest_url)
