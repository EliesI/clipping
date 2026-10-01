FROM python:3.12-slim-trixie
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg fonts-montserrat fonts-dejavu-core fontconfig curl unzip ca-certificates \
      libgl1 libglib2.0-0 nodejs npm \
    && rm -rf /var/lib/apt/lists/*
# yt-dlp a besoin d'un runtime JS pour YouTube
RUN curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh -s -- -y
# Cerveau par défaut : Claude Code en mode non interactif
RUN npm install -g @anthropic-ai/claude-code
WORKDIR /app
COPY pyproject.toml ./
COPY clipfactory ./clipfactory
RUN pip install -e ".[dev]"
# Nimbus Sans (clone libre d'Helvetica) pour le modèle minimal ; couche à part pour ne pas tout reconstruire
RUN apt-get update && apt-get install -y --no-install-recommends fonts-urw-base35 && rm -rf /var/lib/apt/lists/*
