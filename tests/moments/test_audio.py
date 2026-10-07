from clipfactory.moments.audio import audio_peaks, parse_ebur128
from clipfactory.moments.config import AudioCfg


def test_shout_is_a_peak():
    lufs = [-30.0] * 600
    lufs[300:303] = [-15.0, -14.0, -16.0]
    peaks = audio_peaks(lufs, AudioCfg(min_lu=8))
    assert len(peaks) == 1 and peaks[0].t == 301 and "son +16" in peaks[0].detail


def test_sound_coming_back_after_silence_is_not_a_peak():
    lufs = [-70.0] * 300 + [-30.0] * 300                   # micro coupé puis reprise normale
    assert audio_peaks(lufs, AudioCfg(min_lu=8)) == []


def test_parse_ebur128_averages_per_second():
    stderr = ("[Parsed_ebur128_0 @ 0x1] t: 0.1  TARGET:-23 LUFS    M: -30.0 S:-120.7     I: -70.0 LUFS\n"
              "[Parsed_ebur128_0 @ 0x1] t: 0.5  TARGET:-23 LUFS    M: -30.0 S:-120.7     I: -70.0 LUFS\n"
              "[Parsed_ebur128_0 @ 0x1] t: 1.2  TARGET:-23 LUFS    M: -20.0 S:-120.7     I: -70.0 LUFS\n")
    assert parse_ebur128(stderr) == [-30.0, -20.0]


def test_hls_segments_are_fetched_in_parallel_and_joined_in_order(tmp_path):
    import httpx

    from clipfactory.moments.audio import download_hls
    playlist = "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:EVENT\n#EXTINF:10,\n0.ts\n#EXTINF:10,\n1.ts\n#EXTINF:5,\n2.ts\n"

    def answer(req):
        name = req.url.path.rsplit("/", 1)[1]
        return httpx.Response(200, text=playlist if name == "index.m3u8" else f"[{name}]")
    out = download_hls("https://cdn.example/vod/index.m3u8", tmp_path / "audio.ts",
                       http=httpx.Client(transport=httpx.MockTransport(answer)))
    assert out.read_text() == "[0.ts][1.ts][2.ts]"


def test_fmp4_vod_gets_its_init_segment_first(tmp_path):
    import httpx

    from clipfactory.moments.audio import download_hls
    playlist = ('#EXTM3U\n#EXT-X-PLAYLIST-TYPE:EVENT\n#EXT-X-MAP:URI="init-0.mp4"\n#EXTINF:10,\n0.mp4\n#EXTINF:10,\n'
                '1.mp4\n#EXT-X-DISCONTINUITY\n#EXT-X-MAP:URI="init-1.mp4"\n#EXTINF:10,\n2.mp4\n')

    def answer(req):
        name = req.url.path.rsplit("/", 1)[1]
        return httpx.Response(200, text=playlist if name == "index.m3u8" else f"[{name}]")
    out = download_hls("https://cdn.example/vod/index.m3u8", tmp_path / "audio.ts",
                       http=httpx.Client(transport=httpx.MockTransport(answer)))
    assert out.suffix == ".mp4"                     # rediff Twitch récente : morceaux fMP4, en-tête d'abord
    assert out.read_text() == "[init-0.mp4][0.mp4][1.mp4][init-1.mp4][2.mp4]"
