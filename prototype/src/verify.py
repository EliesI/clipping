"""Retranscrit chaque clip rendu : premiers/derniers mots, format et volume."""
import glob, json, subprocess
import numpy as np
from faster_whisper import WhisperModel

model = WhisperModel("large-v3", device="cuda", compute_type="float16")
for f in sorted(glob.glob("output/*.mp4")):
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", f, "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                         capture_output=True, check=True).stdout
    segs, _ = model.transcribe(np.frombuffer(pcm, np.int16).astype(np.float32) / 32768, language=None, word_timestamps=True)
    words = [w for s in segs for w in s.words]
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height,r_frame_rate:format=duration",
                                       "-of", "json", f], capture_output=True, text=True).stdout)
    loud = subprocess.run(["ffmpeg", "-i", f, "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True).stderr
    lufs = [l for l in loud.splitlines() if l.strip().startswith("I:")][-1].strip()
    v = probe["streams"][0]
    print(f"{f}: {v['width']}x{v['height']} {v['r_frame_rate']} {float(probe['format']['duration']):.1f}s {lufs}")
    print("   début:", "".join(w.word for w in words[:6]), f"(1er mot à {words[0].start:.2f}s)")
    print("   fin  :", "".join(w.word for w in words[-6:]), f"(dernier mot fini à {words[-1].end:.2f}s)")
