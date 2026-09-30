"""Transcrit data/source.mp4 avec horodatage par mot -> data/transcript.json"""
import json, subprocess, sys, time
import numpy as np
from faster_whisper import WhisperModel

src = sys.argv[1] if len(sys.argv) > 1 else "data/source.mp4"
t0 = time.time()
model = WhisperModel("large-v3", device="cuda", compute_type="float16")
pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                     capture_output=True, check=True).stdout
audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
segments, info = model.transcribe(
    audio, language=None, word_timestamps=True, beam_size=5,
    vad_filter=True, vad_parameters={"min_silence_duration_ms": 300},
)
out = []
for s in segments:
    out.append({
        "start": s.start, "end": s.end, "text": s.text.strip(),
        "words": [{"w": w.word, "s": w.start, "e": w.end, "p": round(w.probability, 3)} for w in s.words],
    })
    print(f"[{s.start:7.2f}] {s.text.strip()}", flush=True)
json.dump({"duration": info.duration, "segments": out}, open("data/transcript.json", "w"), ensure_ascii=False, indent=1)
print(f"OK {len(out)} segments, langue {info.language}, en {time.time()-t0:.0f}s")
