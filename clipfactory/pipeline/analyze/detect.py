"""Détection par image : corps (YOLO, GPU) et visages (YuNet, OpenCV), en coordonnées normalisées."""
import urllib.request
from pathlib import Path

import cv2
import numpy as np

from clipfactory import progress
from clipfactory.pipeline.analyze.tracking import FrameDets
from clipfactory.storage import atomic_path

YOLO_URL = "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo11n.pt"
YUNET_URL = ("https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/"
             "face_detection_yunet_2023mar.onnx")
SFACE_URL = ("https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/"
             "face_recognition_sface_2021dec.onnx")


def ensure_model(path: Path, url: str) -> Path:
    if not path.exists():
        with atomic_path(path) as tmp, urllib.request.urlopen(url, timeout=120) as r:
            tmp.write_bytes(r.read())
    return path


class Detector:
    def __init__(self, models_dir: Path, batch: int = 32, embed_every: int = 5):
        from ultralytics import YOLO

        self.yolo = YOLO(str(ensure_model(models_dir / "yolo11n.pt", YOLO_URL)))
        self.yunet_path = str(ensure_model(models_dir / "yunet.onnx", YUNET_URL))
        self.sface = cv2.FaceRecognizerSF.create(str(ensure_model(models_dir / "sface.onnx", SFACE_URL)), "")
        self.face = None
        self.batch = batch
        self.embed_every = embed_every

    def _face_rows(self, frame: np.ndarray) -> list[np.ndarray]:
        h, w = frame.shape[:2]
        if self.face is None:
            self.face = cv2.FaceDetectorYN.create(self.yunet_path, "", (w, h), 0.75)
        self.face.setInputSize((w, h))
        _, found = self.face.detect(frame)
        if found is None:
            return []
        return [row for row in found if row[-1] > 0.75 and row[2] > w * 0.04]

    def _feat(self, frame: np.ndarray, row: np.ndarray) -> list[float]:
        return self.sface.feature(self.sface.alignCrop(frame, row)).flatten().tolist()

    def face_feats(self, frame: np.ndarray) -> list[list[float]]:
        """Empreintes de tous les visages d'une image (échantillonnage des orateurs)."""
        return [self._feat(frame, row) for row in self._face_rows(frame)]

    def detect(self, frames: np.ndarray) -> list[FrameDets]:
        out: list[FrameDets] = []
        for k in range(0, len(frames), self.batch):
            progress.report("crop", 100 * k / max(len(frames), 1))
            batch = list(frames[k:k + self.batch])
            results = self.yolo.predict(batch, device=0, classes=[0], conf=0.4, imgsz=640, verbose=False)
            for j, (f, r) in enumerate(zip(batch, results)):
                h, w = f.shape[:2]
                persons = [[x0 / w, y0 / h, x1 / w, y1 / h] for x0, y0, x1, y1 in r.boxes.xyxy.cpu().numpy()]
                rows = self._face_rows(f)
                faces = [[(x + fw / 2) / w, (y + fh / 2) / h, fw / w] for x, y, fw, fh, *_ in rows]
                embed = (k + j) % self.embed_every == 0
                feats = [self._feat(f, row) if embed else None for row in rows]
                out.append(FrameDets(persons=persons, faces=faces, feats=feats))
        return out
