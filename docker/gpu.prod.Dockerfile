# Image GPU de production (clipy-gpu, publiée sur GHCR par GitHub Actions) : point d'entrée RunPod Serverless par
# défaut ; le PC la lance avec `python -m clipfactory.workers.run gpu` et CF_WORKER_REMOTE=1 (compose.gpu.yaml).
# Aucun accès à la base : entrées par RunPod ou l'API des workers, fichiers par R2 (clé « workers »).
FROM nvcr.io/nvidia/cuda:12.8.0-cudnn-runtime-ubuntu24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv ffmpeg fonts-montserrat fonts-dejavu-core fonts-urw-base35 fontconfig \
      libgl1 libglib2.0-0 curl unzip ca-certificates \
    && rm -rf /var/lib/apt/lists/*
# yt-dlp a besoin d'un runtime JS pour YouTube (téléchargements et pré-analyses YouTube, faits sur le PC)
RUN curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh -s -- -y
RUN python3 -m venv /venv
ENV PATH=/venv/bin:$PATH YOLO_CONFIG_DIR=/tmp/Ultralytics
# torch cu128 d'abord : GPU récents (RTX 50xx du PC) et L4 de RunPod (pilote CUDA ≥ 12.8 exigé sur l'hôte)
RUN pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
WORKDIR /app
COPY pyproject.toml ./
COPY clipfactory ./clipfactory
RUN pip install -e ".[gpu,runpod]"
COPY config ./config
# prompt « propose » de la pré-analyse (Opus, appelé depuis le worker)
COPY prompts ./prompts
ARG CLIPY_REVISION=dev
ENV CLIPY_REVISION=$CLIPY_REVISION CF_ENV_FILE="" CF_WORK_DIR=/tmp/clipfactory/work CF_CACHE_DIR=/tmp/clipfactory/cache
CMD ["python", "-m", "clipfactory.workers.runpod_handler"]
