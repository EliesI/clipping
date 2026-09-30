import subprocess
from pathlib import Path


def make_test_video(path: Path, seconds: float = 2.0, size: str = "320x240", fps: int = 25,
                    audio_filter: str | None = None) -> Path:
    """Vidéo de test (mire + son sinusoïdal). `audio_filter` permet par exemple de créer un silence."""
    path.parent.mkdir(parents=True, exist_ok=True)
    audio = f"sine=frequency=440:duration={seconds}" + (f",{audio_filter}" if audio_filter else "")
    subprocess.run(["ffmpeg", "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}:duration={seconds}",
                    "-f", "lavfi", "-i", audio,
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], check=True)
    return path
