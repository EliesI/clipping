import subprocess
from pathlib import Path


def make_test_video(path: Path, seconds: float = 2.0, size: str = "320x240", fps: int = 25,
                    audio_filter: str | None = None, gop: int | None = None) -> Path:
    """Vidéo de test (mire + son sinusoïdal). `audio_filter` permet par exemple de créer un silence."""
    path.parent.mkdir(parents=True, exist_ok=True)
    audio = f"sine=frequency=440:duration={seconds}" + (f",{audio_filter}" if audio_filter else "")
    subprocess.run(["ffmpeg", "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}:duration={seconds}",
                    "-f", "lavfi", "-i", audio,
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    *(["-g", str(gop)] if gop else []),
                    "-c:a", "aac", "-shortest", str(path)], check=True)
    return path


class FakeBrain:
    """Cerveau simulé : renvoie les réponses données dans l'ordre (une exception est levée telle quelle)."""
    backend = "fake"
    model = "fake-model"

    def __init__(self, responses):
        self.responses = list(responses)
        self.prompts = []

    def complete_json(self, prompt, schema):
        from clipfactory.brain.base import BrainResult

        self.prompts.append(prompt)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return BrainResult(data=r, model=self.model, duration_ms=5, input_tokens=100, output_tokens=50)


def make_vfr_video(path: Path, size: str = "160x120", seconds: float = 2.0) -> Path:
    """Vidéo à cadence variable (avec son) : `seconds` à 12 im/s puis `seconds` à 25 im/s, collées sans réencodage."""
    path.parent.mkdir(parents=True, exist_ok=True)
    parts = []
    for rate in (12, 25):
        part = path.with_name(f"{path.stem}.p{rate}.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi",
                        "-i", f"testsrc2=size={size}:rate={rate}:duration={seconds}",
                        "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-video_track_timescale", "12800", "-c:a", "aac", "-shortest",
                        str(part)], check=True)
        parts.append(part)
    listing = path.with_suffix(".txt")
    listing.write_text("".join(f"file '{p}'\n" for p in parts))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
                    "-c", "copy", str(path)], check=True)
    for p in [*parts, listing]:
        p.unlink()
    return path


def put_json(key: str, data) -> None:
    """Écrit un JSON dans le stockage de test (fixture `store`)."""
    import json
    from clipfactory import blobstore
    blobstore.put_bytes(key, json.dumps(data, ensure_ascii=False).encode(), "application/json")


def put_test_video(key: str, tmp_dir: Path, **kwargs) -> Path:
    """Vidéo de test envoyée dans le stockage sous `key` ; renvoie la copie locale (pour sonder sa durée, etc.)."""
    from clipfactory import blobstore
    path = make_test_video(tmp_dir / key.replace("/", "_"), **kwargs)
    blobstore.put_file(key, path)
    return path


HLS_PLAYLIST = (b"#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\nhttp://minio:9000/clipy/secret.ts\n"
                b"#EXT-X-ENDLIST\n")


def make_disguised_video(path: Path, kind: str) -> Path:
    """Faux fichier envoyé sous une extension acceptée : liste de lecture HLS (« hls ») ou vidéo H.264 en FLV
    (« flv », que le MP4 accepterait sans réencodage)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "hls":
        path.write_bytes(HLS_PLAYLIST)
    else:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=96x64:rate=10:duration=2",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "flv", str(path)], check=True)
    return path
