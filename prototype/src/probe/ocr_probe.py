import sys, time; sys.path.insert(0, "src")
from rapidocr_onnxruntime import RapidOCR
from render import read_frames, AH
ocr = RapidOCR()
fr = read_frames(88.8, 121.68)
y0 = int(AH * 0.62)
t = time.time()
for i in range(0, 600, 10):
    res, _ = ocr(fr[i, y0:], use_det=True, use_cls=False, use_rec=True)
    txt = " | ".join(f"{r[1]}({r[2]:.2f},h={int(r[0][2][1]-r[0][0][1])})" for r in (res or []))
    print(f"{i/25:5.1f}s {txt}")
print("sec/frame", (time.time() - t) / 60)
