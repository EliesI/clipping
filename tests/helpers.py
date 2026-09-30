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
