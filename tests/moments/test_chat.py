import httpx

from clipfactory.moments.chat import chat_peaks, count_chat, fetch_chat
from clipfactory.moments.config import ChatCfg


def test_burst_with_emotes_gives_one_peak_shifted_back():
    cfg = ChatCfg(delay_s=8)
    calm = [(float(t), "salut") for t in range(0, 600, 2)]               # 0,5 message/s
    burst = [(300 + i / 10, "KEKW KEKW") for i in range(80)]              # 80 messages en 8 s
    counts = count_chat(calm + burst, 600, cfg)
    peaks = chat_peaks(counts, cfg)
    assert len(peaks) == 1
    assert 290 <= peaks[0].t <= 302 and "rires" in peaks[0].detail and 0 < peaks[0].strength <= 1


def test_clip_requests_from_chat_make_a_peak():
    cfg = ChatCfg()
    msgs = [(float(t), "gg") for t in range(0, 600, 3)] + [(200 + i, "CLIP IT") for i in range(4)]
    assert any("clip" in p.detail for p in chat_peaks(count_chat(msgs, 600, cfg), cfg))


def test_unexpected_gql_answer_means_no_signal():
    http = httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, json=[{"errors": [{"message": "failed integrity check"}]}])))
    counts, why = fetch_chat("123", 600, ChatCfg(), http=http)
    assert counts is None and "integrity" in why
