from clipfactory.moments.audio import audio_peaks, parse_ebur128, spoken_peaks
from clipfactory.moments.peaks import AUDIO, Peak
from clipfactory.moments.config import AudioCfg


def test_shout_is_a_peak():
    lufs = [-30.0] * 600
    lufs[300:303] = [-15.0, -14.0, -16.0]
    peaks = audio_peaks(lufs, AudioCfg(min_lu=8))
    assert len(peaks) == 1 and peaks[0].t == 301 and "son +16" in peaks[0].detail


def test_loud_game_without_the_streamer_speaking_is_not_a_signal():
    peaks = [Peak(100.0, 0.9, AUDIO, "son +18 LU"), Peak(300.0, 0.8, AUDIO, "son +16 LU")]
    words = [{"w": "non", "s": 98.0, "e": 98.6}, {"w": "explosion", "s": 310.0, "e": 310.5}]
    assert [p.t for p in spoken_peaks(peaks, words)] == [100.0]       # 300 : explosion sans un mot autour
    assert spoken_peaks(peaks, []) == []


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


def test_a_passage_takes_only_its_segments_with_their_init_segment():
    from clipfactory.moments.audio import hls_section
    playlist = ('#EXTM3U\n#EXT-X-MAP:URI="init-0.mp4"\n#EXTINF:10,\n0.mp4\n#EXTINF:10,\n1.mp4\n#EXTINF:10,\n2.mp4\n'
                '#EXT-X-DISCONTINUITY\n#EXT-X-MAP:URI="init-1.mp4"\n#EXTINF:10,\n3.mp4\n#EXTINF:10,\n4.mp4\n')
    base = "https://cdn.example/vod/index.m3u8"
    parts, t0, fmp4 = hls_section(playlist, base, 15, 32)        # de la 15e à la 32e seconde
    assert [p.rsplit("/", 1)[1] for p in parts] == ["init-0.mp4", "1.mp4", "2.mp4", "init-1.mp4", "3.mp4"]
    assert t0 == 10 and fmp4
    parts, t0, fmp4 = hls_section("#EXTINF:6,\na.ts\n#EXTINF:6,\nb.ts\n", base, 7, 9)
    assert [p.rsplit("/", 1)[1] for p in parts] == ["b.ts"] and t0 == 6 and not fmp4


def test_a_slice_gets_its_own_playlist_read_from_the_start():
    from clipfactory.moments.audio import sub_playlist
    playlist = ('#EXTM3U\n#EXT-X-VERSION:6\n#EXT-X-TARGETDURATION:10\n#EXT-X-MAP:URI="init-0.mp4"\n'
                '#EXTINF:10.000,\n0.mp4\n#EXTINF:10.000,\n1.mp4\n#EXTINF:10.000,\n2.mp4\n#EXT-X-DISCONTINUITY\n'
                '#EXT-X-MAP:URI="init-1.mp4"\n#EXTINF:10.000,\n3.mp4\n')
    text, t0 = sub_playlist(playlist, "https://cdn.example/vod/index.m3u8", 15, 32)
    assert t0 == 10
    assert text.splitlines() == [
        "#EXTM3U", "#EXT-X-VERSION:6", "#EXT-X-TARGETDURATION:10", "#EXT-X-PLAYLIST-TYPE:VOD",
        '#EXT-X-MAP:URI="https://cdn.example/vod/init-0.mp4"', "#EXTINF:10.000,", "https://cdn.example/vod/1.mp4",
        "#EXTINF:10.000,", "https://cdn.example/vod/2.mp4", "#EXT-X-DISCONTINUITY",
        '#EXT-X-MAP:URI="https://cdn.example/vod/init-1.mp4"', "#EXTINF:10.000,", "https://cdn.example/vod/3.mp4",
        "#EXT-X-ENDLIST"]


class _FakeYDL:
    """yt-dlp factice : `opts` vus, fichier « téléchargé » créé à l'adresse de `outtmpl`."""
    seen: list[dict] = []

    def __init__(self, opts):
        self.opts = opts
        _FakeYDL.seen.append(opts)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download):
        info = {"url": "https://cdn.example/vod/index.m3u8", "ext": "webm"}
        if download:
            from pathlib import Path
            Path(self.prepare_filename(info)).write_bytes(b"raw")
        return info

    def prepare_filename(self, info):
        return self.opts["outtmpl"].replace("%(ext)s", info["ext"])


def _ffmpeg(calls):
    def run(cmd, check=True, **kw):
        from pathlib import Path
        calls.append(cmd)
        Path(cmd[-1]).write_bytes(b"m4a")
    return run


def test_twitch_slice_downloads_only_its_audio_segments(tmp_path, monkeypatch):
    import httpx

    from clipfactory.moments import audio
    playlist = "".join(f"#EXTINF:10,\n{i}.ts\n" for i in range(10))
    fetched = []

    def answer(req):
        name = req.url.path.rsplit("/", 1)[1]
        fetched.append(name)
        return httpx.Response(200, text=playlist if name == "index.m3u8" else f"[{name}]")
    real_client = httpx.Client
    monkeypatch.setattr(audio.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(audio.yt_dlp, "YoutubeDL", _FakeYDL)
    calls = []
    monkeypatch.setattr(audio.subprocess, "run", _ffmpeg(calls))
    out = audio.download_audio("https://www.twitch.tv/videos/123", tmp_path / "audio-25-48.m4a", (25, 48))
    assert out == tmp_path / "audio-25-48.m4a" and out.exists()
    assert sorted(fetched) == ["2.ts", "3.ts", "4.ts", "index.m3u8"]             # jamais toute la rediff
    cmd = calls[0]
    assert cmd[cmd.index("-ss") + 1] == "5.000" and cmd[cmd.index("-t") + 1] == "23.000"
    assert [p.name for p in tmp_path.iterdir()] == ["audio-25-48.m4a"]           # brut supprimé


def test_youtube_slice_downloads_only_its_range(tmp_path, monkeypatch):
    from clipfactory.moments import audio
    _FakeYDL.seen = []
    monkeypatch.setattr(audio.yt_dlp, "YoutubeDL", _FakeYDL)
    calls = []
    monkeypatch.setattr(audio.subprocess, "run", _ffmpeg(calls))
    out = audio.download_audio("https://www.youtube.com/watch?v=x", tmp_path / "audio-100-200.m4a", (100, 200))
    assert out.exists() and "download_ranges" in _FakeYDL.seen[0]
    assert "-ss" not in calls[0] and calls[0][calls[0].index("-t") + 1] == "100.000"
    assert [p.name for p in tmp_path.iterdir()] == ["audio-100-200.m4a"]
    _FakeYDL.seen = []
    audio.download_audio("https://www.youtube.com/watch?v=x", tmp_path / "audio", None)
    assert "download_ranges" not in _FakeYDL.seen[0]                               # vidéo entière : inchangé
