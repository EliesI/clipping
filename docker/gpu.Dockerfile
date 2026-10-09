FROM nvcr.io/nvidia/cuda:12.8.0-cudnn-runtime-ubuntu24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv ffmpeg fonts-montserrat fonts-dejavu-core fontconfig \
      libgl1 libglib2.0-0 curl unzip ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh -s -- -y
RUN python3 -m venv /venv
ENV PATH=/venv/bin:$PATH YOLO_CONFIG_DIR=/tmp/Ultralytics
# torch cu128 d'abord : requis par les GPU Blackwell (RTX 50xx)
RUN pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
WORKDIR /app
COPY pyproject.toml ./
COPY clipfactory ./clipfactory
RUN pip install -e ".[gpu,dev]"
# Nimbus Sans (clone libre d'Helvetica) pour le modèle minimal ; couche à part pour ne pas tout reconstruire
RUN apt-get update && apt-get install -y --no-install-recommends fonts-urw-base35 && rm -rf /var/lib/apt/lists/*
