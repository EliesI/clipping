"""Décodage de la source → composition image par image en Python → encodage ffmpeg avec sous-titres et audio."""
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path

from clipfactory import progress
from clipfactory.config import Grade
from clipfactory.media import iter_frames
from clipfactory.montage.cuts import kept_spans
from clipfactory.pipeline.analyze.plan import ClipPlan
from clipfactory.pipeline.render.audio import AudioLayer, audio_graph
from clipfactory.pipeline.render.broll import BrollLayer
from clipfactory.pipeline.render.debug import debug_frame, debug_size
from clipfactory.pipeline.render.frame import CamLayout, GameLayout, compose, paint_overlays

ENCODERS = {
    "x264": ["-c:v", "libx264", "-preset", "slow", "-crf", "18"],
    "nvenc": ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19", "-b:v", "0"],
}


def _filter_path(path: Path) -> str:
    """Échappe un chemin pour le graphe de filtres ffmpeg (deux niveaux : option du filtre, puis graphe)."""
    def esc(text: str, chars: str) -> str:
        return "".join("\\" + c if c in chars else c for c in text)
    return esc(esc(str(path), "\\':"), "\\',;[]")


def grade_filter(g: Grade | None) -> str:
    """Chaîne de filtres ffmpeg de l'étalonnage, vide sans étalonnage."""
    if g is None:
        return ""
    def rgb(prefix: str, v: tuple[float, float, float]) -> list[str]:
        return [f"{c}{prefix}={x:g}" for c, x in zip("rgb", v) if x]
    parts = [f"eq=brightness={g.brightness:g}:contrast={g.contrast:g}:saturation={g.saturation:g}:gamma={g.gamma:g}"]
    balance = rgb("s", g.shadows) + rgb("m", g.midtones) + rgb("h", g.highlights)
    if balance:
        parts.append("colorbalance=" + ":".join(balance))
    if g.curve:
        parts.append("curves=all='" + " ".join(f"{a:g}/{b:g}" for a, b in g.curve) + "'")
    if g.vignette:
        parts.append(f"vignette=angle={g.vignette:g}")
    return ",".join(parts) + ","


def render_clip(src: Path, plan: ClipPlan, ass_path: Path, dst: Path, encoder: str, face_frac: float,
                out_w: int = 1080, out_h: int = 1920, grade: Grade | None = None, band: int = 0,
                debug_dst: Path | None = None, title_zone: tuple[int, int] | None = None,
                sfx_path: Path | None = None, broll: Sequence[BrollLayer] = (),
                audio_layers: Sequence[AudioLayer] = (), voice_volume: float = 1.0,
                cam: CamLayout | None = None, game: GameLayout | None = None,
                skip: Sequence[tuple[int, int]] = (), src_frames: int = 0,
                overlays: Sequence[dict] = ()) -> int:
    """Rendu du clip ; avec `debug_dst`, écrit aussi la vidéo de debug (source annotée + rendu, sans sous-titres).
    `skip` : images de la source à sauter (passages coupés, relatives à plan.start), sur `src_frames` images source ;
    `plan` ne contient alors que les images gardées. `overlays` : incrustations ({start, end, src, dst}, temps source),
    collées par-dessus l'image (et le B-roll), dans l'ordre."""
    dur = plan.end - plan.start
    src_end = plan.start + (src_frames or plan.frames) / plan.fps if skip else plan.end
    keep = [(a / plan.fps, b / plan.fps) for a, b in kept_spans(src_frames, list(skip))] if skip else ()
    extra_inputs, audio = audio_graph(dur, voice_volume, sfx_path is not None, audio_layers, keep)
    cmd = ["ffmpeg", "-v", "error", "-y",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{out_w}x{out_h}", "-r", plan.fps_str, "-i", "-",
           "-ss", f"{plan.start:.3f}", "-to", f"{src_end:.3f}", "-i", str(src),
           *(["-i", str(sfx_path)] if sfx_path is not None else []), *extra_inputs,
           "-filter_complex", f"[0:v]{grade_filter(grade)}ass={_filter_path(ass_path)}[v];{audio}", "-map", "[v]", "-map", "[a]",
           *ENCODERS[encoder], "-pix_fmt", "yuv420p", "-r", plan.fps_str,
           "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dst)]
    dbg = None
    if debug_dst is not None:
        vis_w, fin_w, dh = debug_size(plan.src_w, plan.src_h, out_w, out_h)
        dbg = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
                                "-s", f"{vis_w + fin_w}x{dh}", "-r", plan.fps_str, "-i", "-", "-c:v", "libx264",
                                "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p", str(debug_dst)],
                               stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    with tempfile.TemporaryFile() as errf:
        enc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=errf)
        gen = iter_frames(src, plan.start, src_end, plan.src_w, plan.src_h, plan.fps_str)
        written = 0
        total = max(1, round((plan.end - plan.start) * plan.fps))
        cut = iter(skip)
        nxt_cut = next(cut, None)
        try:
            i = -1
            for j, frame in enumerate(gen):
                while nxt_cut is not None and j >= nxt_cut[1]:
                    nxt_cut = next(cut, None)
                if nxt_cut is not None and nxt_cut[0] <= j:
                    continue                     # image d'un passage coupé
                i += 1
                if i >= plan.frames:
                    break
                shot, k = plan.locate(i)
                out = compose(frame, shot, k, face_frac, out_w, out_h, band, cam, game)
                t = i / plan.fps
                for layer in broll:
                    over = layer.frame_at(t)
                    if over is not None:
                        out = over.copy() if overlays else over     # image du B-roll gardée intacte
                if overlays:
                    paint_overlays(out, frame, overlays, plan.start + j / plan.fps)
                enc.stdin.write(out.tobytes())
                if dbg is not None:
                    dbg.stdin.write(debug_frame(frame, out, shot, k, i / plan.fps, face_frac, band,
                                                title_zone, out_w, out_h).tobytes())
                written += 1
                if written % 30 == 0:            # avancement réel (E3), limité à un envoi toutes les 5 s
                    progress.report("render", 100 * written / total)
        except BrokenPipeError:
            pass  # ffmpeg a échoué : l'erreur est lue ci-dessous
        except BaseException:
            enc.kill()
            enc.wait()
            raise
        finally:
            gen.close()
            for layer in broll:
                layer.close()
            if dbg is not None:
                try:
                    dbg.stdin.close()
                except BrokenPipeError:
                    pass
                dbg.wait()
            try:
                enc.stdin.close()
            except BrokenPipeError:
                pass
        enc.wait()
        if enc.returncode != 0:
            errf.seek(0)
            raise RuntimeError(f"encodage ffmpeg en échec : {errf.read().decode(errors='replace')[-2000:]}")
    if abs(written - plan.frames) > 1:
        raise RuntimeError(f"nombre d'images inattendu : {written} écrites pour {plan.frames} prévues")
    return written
