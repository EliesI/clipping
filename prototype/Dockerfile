FROM nvidia/cuda:12.8.0-cudnn-runtime-ubuntu24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv ffmpeg fonts-montserrat fonts-dejavu-core libgl1 libglib2.0-0 curl unzip ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh -s -- -y
RUN python3 -m venv /venv
ENV PATH=/venv/bin:$PATH
RUN pip install --no-cache-dir -U "yt-dlp[default]" faster-whisper mediapipe opencv-python-headless numpy rapidocr_onnxruntime
WORKDIR /app
# Détection de corps (YOLO) pour le suivi ; torch cu128 pour les GPU Blackwell (RTX 50xx)
RUN pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cu128 \
    && pip install --no-cache-dir ultralytics
