import httpx

from clipfactory.db.models import TaskKind
from clipfactory.pipeline import scribe, transcribe as tr
from clipfactory.queue import enqueue
from clipfactory.storage import read_transcript, source_key
from tests.helpers import put_test_video

RESPONSE = {"language_code": "fra", "text": "...", "words": [
    {"text": "Alpha", "start": 5.0, "end": 5.3, "type": "word", "logprob": -0.4},
    {"text": " ", "start": 5.3, "end": 5.3, "type": "spacing"},
    {"text": "is", "start": 5.3, "end": 5.4, "type": "word", "logprob": -0.2},
    {"text": "frozen.", "start": 5.4, "end": 5.9, "type": "word", "logprob": -0.3},
    {"text": "Il", "start": 7.3, "end": 7.4, "type": "word", "logprob": -0.1},
    {"text": "aurait", "start": 7.4, "end": 7.6, "type": "word", "logprob": -0.1},
    {"text": "dû", "start": 7.6, "end": 7.7, "type": "word", "logprob": -0.1},
    {"text": "être", "start": 7.7, "end": 7.9, "type": "word", "logprob": -0.1},
    {"text": "avec", "start": 7.9, "end": 8.0, "type": "word", "logprob": -0.1},
    {"text": "moi,", "start": 8.0, "end": 8.2, "type": "word", "logprob": -0.1},
    {"text": "lui.", "start": 8.2, "end": 8.4, "type": "word", "logprob": 0.0},
    {"text": "You're", "start": 11.0, "end": 11.2, "type": "word", "logprob": -0.5},
    {"text": "gonna", "start": 11.2, "end": 11.4, "type": "word", "logprob": -0.5},
    {"text": "be", "start": 11.4, "end": 11.5, "type": "word", "logprob": -0.5},
    {"text": "fine.", "start": 11.5, "end": 11.8, "type": "word", "logprob": -0.5},
    {"text": "Un", "start": 15.9, "end": 16.0, "type": "word", "logprob": -0.1},
    {"text": "petit", "start": 16.0, "end": 16.3, "type": "word", "logprob": -0.1},
    {"text": "clip.", "start": 16.3, "end": 16.6, "type": "word", "logprob": -0.1}]}


def test_scribe_keeps_the_streamer_and_drops_english_game_lines():
    data = scribe.to_transcript(RESPONSE, duration=30.0)
    assert data["language"] == "fr"
    assert [s["text"] for s in data["segments"]] == ["Il aurait dû être avec moi, lui.", "Un petit clip."]
    assert [w["w"] for w in data["words"]][:3] == [" Il", " aurait", " dû"]
    assert data["words"][0]["s"] == 7.3 and 0 < data["words"][0]["p"] <= 1


def test_transcribe_uses_scribe_then_whisper_only_as_fallback(session, video, store, tmp_path, monkeypatch):
    put_test_video(source_key(video.id), tmp_path, seconds=2)
    monkeypatch.setattr(tr, "scribe_key", lambda: "k")
    monkeypatch.setattr(scribe, "call", lambda path, key, http=None: RESPONSE)
    monkeypatch.setattr(tr, "whisper_model", lambda name: (_ for _ in ()).throw(AssertionError("Whisper appelé")))
    tr.transcribe(session, enqueue(session, TaskKind.TRANSCRIBE, video_id=video.id))
    assert read_transcript(video.id)["segments"][0]["text"] == "Il aurait dû être avec moi, lui."
    assert video.language == "fr"

    def down(path, key, http=None):
        raise httpx.ConnectError("panne")
    monkeypatch.setattr(scribe, "call", down)
    used = []
    monkeypatch.setattr(tr, "whisper_transcript", lambda audio: used.append(1) or {
        "language": "fr", "duration": 2.0, "segments": [{"start": 0, "end": 1, "text": "secours"}], "words": []})
    tr.transcribe(session, enqueue(session, TaskKind.TRANSCRIBE, video_id=video.id))
    assert used and read_transcript(video.id)["segments"][0]["text"] == "secours"


def test_game_voice_is_dropped_but_a_clear_teammate_is_kept():
    def w(t, s, sp, lp):
        return {"text": t, "start": s, "end": s + 0.2, "type": "word", "logprob": lp, "speaker_id": sp}
    resp = {"language_code": "fra", "words": [
        w("Il", 7.3, "speaker_0", -0.1), w("aurait", 7.5, "speaker_0", 0.0), w("dû", 7.7, "speaker_0", -0.8),
        w("être", 7.9, "speaker_0", 0.0), w("là.", 8.1, "speaker_0", 0.0),
        w("Hack", 9.0, "speaker_1", -1.4), w("pas", 9.2, "speaker_1", -1.7), w("de", 9.4, "speaker_1", -0.1),
        w("frozen.", 9.6, "speaker_1", -0.9),
        w("Vas-y", 12.0, "speaker_2", -0.1), w("frérot.", 12.3, "speaker_2", 0.0),
        w("Un", 15.9, "speaker_0", 0.0), w("petit", 16.1, "speaker_0", 0.0), w("clip.", 16.3, "speaker_0", 0.0)]}
    texts = [s["text"] for s in scribe.to_transcript(resp, duration=30.0)["segments"]]
    assert texts == ["Il aurait dû être là.", "Vas-y frérot.", "Un petit clip."]
