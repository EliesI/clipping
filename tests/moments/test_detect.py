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
    transcript = {"language": "fr", "duration": 600, "words": [],
                  "segments": [{"start": float(t), "end": float(t + 10), "text": "bla"} for t in range(0, 600, 10)]}
    (cache / "transcript.json").write_text(json.dumps(transcript))
    det = detect(Source("file", str(tmp_path / "v.mp4")), cache, MomentsConfig(), brain=FakeBrain())
    assert det.proposals[0].title == "Il hurle" and det.proposals[0].reasons
    assert "clips des spectateurs" in " ".join(det.missing) and "chat" in " ".join(det.missing)
    assert det.input_tokens == 1000 and det.brain_eur > 0
