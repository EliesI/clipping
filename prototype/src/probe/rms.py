import subprocess, sys, numpy as np
for r in sys.argv[1:]:
    s, e = map(float, r.split(":"))
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(s), "-to", str(e), "-i", "data/source.mp4",
                          "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True).stdout
    a = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
    win = 800  # 50 ms
    db = [20 * np.log10(np.sqrt(np.mean(a[i:i + win] ** 2)) + 1e-9) for i in range(0, len(a) - win, win)]
    print(f"== {r}")
    print("  ".join(f"{s + k * 0.05:.2f}:{d:5.0f}" for k, d in enumerate(db)))
