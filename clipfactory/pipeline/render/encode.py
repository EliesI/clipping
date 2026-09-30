"""Décodage de la source → composition image par image en Python → encodage ffmpeg avec sous-titres et audio."""
import subprocess
from pathlib import Path

from clipfactory.media import iter_frames
from clipfactory.pipeline.analyze.plan import ClipPlan
from clipfactory.pipeline.render.frame import compose

ENCODERS = {
    "x264": ["-c:v", "libx264", "-preset", "slow", "-crf", "18"],
    "nvenc": ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19", "-b:v", "0"],
}


def render_clip(src: Path, plan: ClipPlan, ass_path: Path, dst: Path, encoder: str, face_frac: float,
                out_w: int = 1080, out_h: int = 1920) -> int:
    dur = plan.end - plan.start
    audio = (f"[1:a]loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=in:d=0.05,"
             f"afade=t=out:st={max(dur - 0.15, 0):.2f}:d=0.15,aresample=48000[a]")
    cmd = ["ffmpeg", "-v", "error", "-y",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{out_w}x{out_h}", "-r", plan.fps_str, "-i", "-",
           "-ss", f"{plan.start:.3f}", "-to", f"{plan.end:.3f}", "-i", str(src),
           "-filter_complex", f"[0:v]ass='{ass_path}'[v];{audio}", "-map", "[v]", "-map", "[a]",
           *ENCODERS[encoder], "-pix_fmt", "yuv420p", "-r", plan.fps_str,
           "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dst)]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    written = 0
    try:
        for i, frame in enumerate(iter_frames(src, plan.start, plan.end, plan.src_w, plan.src_h)):
            shot, k = plan.locate(i)
            enc.stdin.write(compose(frame, shot, k, face_frac, out_w, out_h).tobytes())
            written += 1
    except BrokenPipeError:
        pass  # ffmpeg a échoué : l'erreur est lue ci-dessous
    _, err = enc.communicate()
    if enc.returncode != 0:
        raise RuntimeError(f"encodage ffmpeg en échec : {err.decode(errors='replace')[-2000:]}")
    return written
