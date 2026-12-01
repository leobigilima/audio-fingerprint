# One container serving the API and the frontend on one port (deploy/server.py).
#
# The fingerprint database is not in git -- it is a build product of the
# ingest pipeline, ~150 MB -- so it is downloaded at image build time from the
# GitHub release it is published under:
#
#   docker build --build-arg DB_URL=https://github.com/<you>/<repo>/releases/download/<tag>/fingerprints.sqlite -t fingerprint .
#   docker run -p 7860:7860 fingerprint
#
# Port 7860 is the Hugging Face Spaces convention; set PORT to override.

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=7860 \
    FINGERPRINT_DB=data/fingerprints.sqlite FINGERPRINT_CORPUS=expanded

# Hugging Face Spaces runs the container as uid 1000.
RUN useradd -m -u 1000 app
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend backend
COPY frontend frontend
COPY deploy deploy

ARG DB_URL
RUN test -n "$DB_URL" || (echo "Pass --build-arg DB_URL=<release asset URL>" && exit 1) \
 && mkdir -p data \
 && python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], 'data/fingerprints.sqlite')" "$DB_URL" \
 && chown -R app:app /app

USER app
EXPOSE 7860
CMD ["sh", "-c", "uvicorn deploy.server:app --host 0.0.0.0 --port ${PORT}"]
