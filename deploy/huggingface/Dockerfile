# Dockerfile for a Hugging Face Space (SDK: Docker).
#
# A Space is its own git repository, so instead of copying the code there this
# builds from the public GitHub repository and the database release asset.
# Set both as Space variables (Settings -> Variables); Hugging Face passes
# Space variables to the build as build arguments.
#
#   REPO_URL  https://github.com/<you>/audio-fingerprint.git
#   DB_URL    https://github.com/<you>/audio-fingerprint/releases/download/v1.0/fingerprints.sqlite

FROM python:3.13-slim

RUN apt-get update && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=7860 \
    FINGERPRINT_DB=data/fingerprints.sqlite FINGERPRINT_CORPUS=expanded

RUN useradd -m -u 1000 app
WORKDIR /app

ARG REPO_URL
ARG DB_URL
RUN test -n "$REPO_URL" -a -n "$DB_URL" || (echo "Set REPO_URL and DB_URL as Space variables" && exit 1) \
 && git clone --depth 1 "$REPO_URL" /tmp/src \
 && cp -r /tmp/src/requirements.txt /tmp/src/backend /tmp/src/frontend /tmp/src/deploy . \
 && rm -rf /tmp/src \
 && pip install --no-cache-dir -r requirements.txt \
 && mkdir -p data \
 && python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], 'data/fingerprints.sqlite')" "$DB_URL" \
 && chown -R app:app /app

USER app
EXPOSE 7860
CMD ["sh", "-c", "uvicorn deploy.server:app --host 0.0.0.0 --port ${PORT}"]
