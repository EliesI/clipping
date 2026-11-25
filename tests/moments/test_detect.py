import json

from clipfactory.brain.base import BrainResult
from clipfactory.moments.config import MomentsConfig
from clipfactory.moments.detect import Source, detect, parse_source


def test_parse_source():
    assert parse_source("https://www.twitch.tv/videos/2890845214") == Source("twitch_vod", "2890845214")
    assert parse_source("https://youtu.be/abc").kind == "url"


class FakeBrain:
    backend, model = "fake", "claude-opus-5-5"

    def complete_json(self, prompt, schema):
        assert ">>> SIGNAL" in prompt
        return BrainResult({"moments": [{"start": 290, "end": 330, "score": 8, "hook": "h", "reason": "cri",
                                         "title_idea": "Il hurle", "flags": []}]}, self.model, 10, 1000, 100)


def test_file_source_without_chat_or_clips_still_gives_moments(tmp_path):
    cache = tmp_path / "c"
    cache.mkdir()
    lufs = [-30.0] * 600
    lufs[300:303] = [-12.0] * 3
    (cache / "lufs.json").write_text(json.dumps(lufs))
    (cache / "info.json").write_text(json.dumps({"duration_s": 600, "title": "x"}))
    transcript = {"language": "fr", "duration": 600, "words": [{"w": "aaah", "s": 300.5, "e": 301.5}],
                  "segments": [{"start": float(t), "end": float(t + 10), "text": "bla"} for t in range(0, 600, 10)]}
    (cache / "transcript.json").write_text(json.dumps(transcript))
    det = detect(Source("file", str(tmp_path / "v.mp4")), cache, MomentsConfig(), brain=FakeBrain())
    assert det.proposals[0].title == "Il hurle" and det.proposals[0].reasons
    assert "clips des spectateurs" in " ".join(det.missing) and "chat" in " ".join(det.missing)
    assert det.input_tokens == 1000 and det.brain_eur > 0


def test_loud_peak_counts_only_when_someone_speaks(tmp_path):
    cache = tmp_path / "c"
    cache.mkdir()
    lufs = [-30.0] * 600
    lufs[100:103] = [-12.0] * 3                 # cri du streamer
    lufs[400:403] = [-12.0] * 3                 # explosion du jeu, sans un mot
    (cache / "lufs.json").write_text(json.dumps(lufs))
    (cache / "info.json").write_text(json.dumps({"duration_s": 600}))
    (cache / "transcript.json").write_text(json.dumps({"language": "fr", "duration": 600, "segments": [],
                                                       "words": [{"w": "non", "s": 100.4, "e": 101.0}]}))
    det = detect(Source("file", str(tmp_path / "v.mp4")), cache, MomentsConfig(), use_ai=False)
    assert len(det.proposals) == 1 and 95 <= (det.proposals[0].start + det.proposals[0].end) / 2 <= 105


def test_failed_twitch_auth_reason_has_no_url(tmp_path):
    import httpx

    from clipfactory.moments.twitch_api import TwitchApi
    cache = tmp_path / "c"
    cache.mkdir()
    (cache / "lufs.json").write_text(json.dumps([-30.0] * 60))
    (cache / "chat-absent.txt").write_text("chat indisponible : test")
    (cache / "transcript.json").write_text(json.dumps({"language": "fr", "duration": 60, "words": [], "segments": []}))
    api = TwitchApi("cid", "s3cret", http=httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(400, json={"message": "invalid client secret"}))))
    det = detect(Source("twitch_vod", "42"), cache, MomentsConfig(), use_ai=False, twitch=api)
    assert not any("s3cret" in w or "http" in w for w in det.missing)


def test_window_limits_the_analysis_to_one_slice(tmp_path):
    cache = tmp_path / "c"
    cache.mkdir()
    lufs = [-30.0] * 60
    lufs[30:32] = [-10.0, -10.0]
    (cache / "info.json").write_text(json.dumps({"duration_s": 7200}))
    (cache / "lufs-10-70.json").write_text(json.dumps(lufs))
    (cache / "transcript-10-70.json").write_text(json.dumps({"language": "fr", "duration": 60,
                                                              "words": [{"w": "quoi", "s": 30.2, "e": 30.8}],
                                                              "segments": []}))
    det = detect(Source("file", str(tmp_path / "v.mp4")), cache, MomentsConfig(), use_ai=False, window=(10, 70))
    assert det.duration_s == 60 and det.proposals and all(0 <= p.start < p.end <= 60 for p in det.proposals)


def test_agent_slice_fetches_only_its_chat_and_audio(tmp_path, monkeypatch):
    from clipfactory.moments import detect as mod
    from clipfactory.moments.chat import ChatCounts
    cache = tmp_path / "c"
    cache.mkdir()
    (cache / "info.json").write_text(json.dumps({"duration_s": 20000}))
    (cache / "clips.json").write_text("[]")
    (cache / "transcript-3600-7200.json").write_text(json.dumps({"language": "fr", "duration": 3600, "words": [],
                                                                  "segments": []}))
    seen = {}

    def chat(ref, end, cfg, start=0.0):
        seen["chat"] = (ref, end, start)
        msgs = [1] * 3601
        return ChatCounts(msgs, [0] * 3601, [0] * 3601), ""

    def download(url, dest, window=None):
        seen["audio"] = (dest.name, window)
        return dest
    monkeypatch.setattr(mod, "fetch_chat", chat)
    monkeypatch.setattr(mod.audio_sig, "download_audio", download)
    monkeypatch.setattr(mod.audio_sig, "loudness", lambda path: [-30.0] * 3600)
    detect(Source("twitch_vod", "42"), cache, MomentsConfig(), use_ai=False, window=(3600, 7200), section=True)
    assert seen == {"chat": ("42", 7200, 3600), "audio": ("audio-3600-7200.m4a", (3600, 7200))}
    assert (cache / "chat-3600-7200.json").exists() and not (cache / "chat.json").exists()
