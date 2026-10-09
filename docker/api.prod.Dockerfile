# Image de production de l'API, du worker io et des sauvegardes (construite par GitHub Actions, publiée sur GHCR).
FROM public.ecr.aws/docker/library/python:3.12-slim-trixie
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg fonts-montserrat fonts-dejavu-core fonts-urw-base35 fontconfig curl unzip ca-certificates gnupg \
      libgl1 libglib2.0-0 \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc | gpg --dearmor -o /usr/share/keyrings/pgdg.gpg \
    && echo "deb [signed-by=/usr/share/keyrings/pgdg.gpg] https://apt.postgresql.org/pub/repos/apt trixie-pgdg main" \
       > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/*
# yt-dlp a besoin d'un runtime JS pour YouTube
RUN curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh -s -- -y
WORKDIR /app
COPY pyproject.toml alembic.ini ./
COPY clipfactory ./clipfactory
RUN pip install -e .
COPY config ./config
COPY prompts ./prompts
RUN useradd --create-home --uid 10001 clipy && mkdir -p /tmp/clipfactory && chown clipy /tmp/clipfactory
USER clipy
ARG CLIPY_REVISION=dev
ENV CF_ENV_FILE="" CLIPY_REVISION=$CLIPY_REVISION
CMD ["uvicorn", "clipfactory.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
