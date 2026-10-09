FROM public.ecr.aws/docker/library/python:3.12-slim-trixie
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg fonts-montserrat fonts-dejavu-core fontconfig curl unzip ca-certificates \
      libgl1 libglib2.0-0 nodejs npm \
    && rm -rf /var/lib/apt/lists/*
# pg_dump / pg_restore de la même version majeure que le serveur (PostgreSQL 16) pour les sauvegardes
RUN apt-get update && apt-get install -y --no-install-recommends gnupg \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc | gpg --dearmor -o /usr/share/keyrings/pgdg.gpg \
    && echo "deb [signed-by=/usr/share/keyrings/pgdg.gpg] https://apt.postgresql.org/pub/repos/apt trixie-pgdg main" \
       > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-16 \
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
