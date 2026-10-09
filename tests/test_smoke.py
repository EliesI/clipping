from clipfactory import smoke


class FakeClient:
    """API du site simulée : recherche, choix, rendu, miniature."""
    def __init__(self, game_status="ok", fail_render=False):
        self.game_status, self.fail_render, self.chosen = game_status, fail_render, None

        class Http:
            def get(_, path):
                class R:
                    status_code = 307
                    headers = {"location": "https://r2.example/thumb.jpg"}
                return R()
        self.http = Http()

    def post(self, path, body):
        if path == "/me/videos":
            return {"id": 10}
        self.chosen = body["moment_ids"]
        return {"created": 1}

    def get(self, path):
        if path == "/me/videos/10/moments":
            return {"state": "choosing", "game": {"status": self.game_status},
                    "moments": [{"id": 1, "potential": 70, "sources": []},
                                {"id": 2, "potential": 92, "sources": [{"kind": "game", "detail": "triplé"}]}]}
        status = "failed" if self.fail_render else "to_review"
        return [{"parent_id": 10, "clips": [{"id": 5, "status": status, "has_render": True, "thumb_v": 1}]}]


def test_a_scenario_goes_from_link_to_rendered_clip(monkeypatch):
    class Image:
        status_code, content = 200, b"\xff\xd8..."
    monkeypatch.setattr(smoke.httpx, "get", lambda *a, **k: Image())
    c = FakeClient()
    ok, detail, vid = smoke.run_one(c, smoke.SCENARIOS[0])
    assert ok and vid == 10 and c.chosen == [2]                 # le meilleur moment est choisi
    assert "2 moments, 1 signaux de kills" in detail


def test_unread_kills_or_failed_render_are_failures(monkeypatch):
    monkeypatch.setattr(smoke, "POLL_S", 0)
    ok, detail, _ = smoke.run_one(FakeClient(game_status="unknown_game"), smoke.SCENARIOS[0])
    assert not ok and "kills non lus" in detail
    ok, detail, _ = smoke.run_one(FakeClient(fail_render=True), smoke.SCENARIOS[1])
    assert not ok and "rendu en échec" in detail
