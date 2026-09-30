import sys; sys.path.insert(0, "src")
import cv2, numpy as np
from render import read_frames, FPS
fr = read_frames(297.72, 372.46)
small = [cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (64, 36)).astype(np.float32) for f in fr]
d = [0] + [float(np.mean(np.abs(small[i] - small[i-1]))) for i in range(1, len(small))]
d = np.array(d)
# pic local : grand saut isolé par rapport au voisinage (le mouvement de caméra donne des diffs élevées mais continues)
peaks = []
for i in range(1, len(d)):
    neigh = np.median(np.r_[d[max(1, i-6):i], d[i+1:i+7]])
    if d[i] > 18 and d[i] > 3 * neigh:
        peaks.append((i, round(i / FPS, 2), round(d[i], 1), round(neigh, 1)))
print(len(fr), "frames;", len(peaks), "cuts")
for p in peaks: print(p)
