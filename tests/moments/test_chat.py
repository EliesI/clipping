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


def test_chat_is_paged_by_offset_without_cursor():
    pages = {0: [("a", 5, "salut"), ("b", 40, "KEKW")], 41: [("c", 90, "gg")], 91: []}

    def answer(req):
        body = req.read().decode()
        assert '"cursor"' not in body                    # la pagination par curseur exige un jeton d'intégrité
        off = int(__import__("json").loads(body)[0]["variables"]["contentOffsetSeconds"])
        edges = [{"cursor": "x", "node": {"id": i, "contentOffsetSeconds": t, "message": {"fragments": [{"text": m}]}}}
                 for i, t, m in pages[off]]
        return httpx.Response(200, json=[{"data": {"video": {"comments": {
            "edges": edges, "pageInfo": {"hasNextPage": bool(edges)}}}}}])

    counts, why = fetch_chat("123", 120, ChatCfg(), http=httpx.Client(transport=httpx.MockTransport(answer)))
    assert why == "" and sum(counts.messages) == 3 and counts.emotes[40] == 1


def test_transient_failure_is_flagged_and_unknown_duration_keeps_comments():
    def boom(req):
        raise httpx.ConnectTimeout("lent")
    counts, why = fetch_chat("1", 600, ChatCfg(), http=httpx.Client(transport=httpx.MockTransport(boom)))
    assert counts is None and why.startswith("chat temporairement indisponible")
    assert sum(count_chat([(10.0, "a"), (500.0, "b")], 0, ChatCfg()).messages) == 2


def test_chat_of_a_slice_starts_at_its_offset_and_is_relative():
    offsets = []

    def answer(req):
        off = int(__import__("json").loads(req.read().decode())[0]["variables"]["contentOffsetSeconds"])
        offsets.append(off)
        edges = [{"cursor": "x", "node": {"id": "a", "contentOffsetSeconds": 3605, "message": {"fragments": [
            {"text": "KEKW"}]}}}] if off == 3600 else []
        return httpx.Response(200, json=[{"data": {"video": {"comments": {
            "edges": edges, "pageInfo": {"hasNextPage": bool(edges)}}}}}])

    counts, why = fetch_chat("123", 7200, ChatCfg(), http=httpx.Client(transport=httpx.MockTransport(answer)),
                             start=3600)
    assert offsets[0] == 3600 and len(counts.messages) == 3601 and counts.messages[5] == 1
