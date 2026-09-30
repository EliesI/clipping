"""Détection par image : corps (YOLO, GPU) et visages (YuNet, OpenCV), en coordonnées normalisées."""
import urllib.request
from pathlib import Path

import cv2
import numpy as np

from clipfactory.pipeline.analyze.tracking import FrameDets
from clipfactory.storage import atomic_path

YOLO_URL = "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo11n.pt"
YUNET_URL = ("https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/"
             "face_detection_yunet_2023mar.onnx")


def ensure_model(path: Path, url: str) -> Path:
    if not path.exists():
        with atomic_path(path) as tmp, urllib.request.urlopen(url, timeout=120) as r:
            tmp.write_bytes(r.read())
    return path


class Detector:
    def __init__(self, models_dir: Path, batch: int = 32):
        from ultralytics import YOLO

        self.yolo = YOLO(str(ensure_model(models_dir / "yolo11n.pt", YOLO_URL)))
        self.yunet_path = str(ensure_model(models_dir / "yunet.onnx", YUNET_URL))
        self.face = None
        self.batch = batch

    def _faces(self, frame: np.ndarray) -> list[list[float]]:
        h, w = frame.shape[:2]
        if self.face is None:
            self.face = cv2.FaceDetectorYN.create(self.yunet_path, "", (w, h), 0.75)
        self.face.setInputSize((w, h))
        _, found = self.face.detect(frame)
        if found is None:
            return []
        return [[(x + fw / 2) / w, (y + fh / 2) / h, fw / w]
                for x, y, fw, fh, *rest in found if rest[-1] > 0.75 and fw > w * 0.04]

    def detect(self, frames: np.ndarray) -> list[FrameDets]:
        out: list[FrameDets] = []
        for k in range(0, len(frames), self.batch):
            batch = list(frames[k:k + self.batch])
            results = self.yolo.predict(batch, device=0, classes=[0], conf=0.4, imgsz=640, verbose=False)
            for f, r in zip(batch, results):
                h, w = f.shape[:2]
                persons = [[x0 / w, y0 / h, x1 / w, y1 / h] for x0, y0, x1, y1 in r.boxes.xyxy.cpu().numpy()]
                out.append(FrameDets(persons=persons, faces=self._faces(f)))
        return out
