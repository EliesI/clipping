import sys; sys.path.insert(0, "src")
import cv2, numpy as np
from render import read_frames, AH
fr = read_frames(88.8, 121.68)
y0, y1 = int(AH*0.66), int(AH*0.95)
for i in range(0, len(fr), 5):
    b = fr[i, y0:y1]
    hsv = cv2.cvtColor(b, cv2.COLOR_BGR2HSV)
    white = (hsv[..., 2] > 235) & (hsv[..., 1] < 35)
    edges = cv2.Canny(cv2.cvtColor(b, cv2.COLOR_BGR2GRAY), 80, 200) > 0
    near = cv2.dilate(edges.astype(np.uint8), np.ones((3, 3))) > 0
    print(f"{i/25:5.1f}s w={white.mean()*1000:5.1f} t={(white & near).mean()*1000:5.1f}")
