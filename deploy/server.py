"""
Single-process deployment: the API plus the static frontend on one origin.

In development the frontend and API run as two servers (ports 5174 and 8000)
so either can be restarted alone. A free host gives you one port, so this
module serves both from it:

    uvicorn deploy.server:app --host 0.0.0.0 --port 7860

The API module itself stays exactly as audited -- no static mount, no route
that takes a path. The mount is added here, after every API route is
registered, so /health, /tracks and /identify always win and everything else
falls through to the frontend directory. StaticFiles refuses paths that
resolve outside that directory.

frontend/serve.py argues the opposite for development, and both hold: the
point there is that the API process never holds a route that could reach
audio. In the image that is true of the filesystem as well -- .dockerignore
leaves out data/ and matlab_reference/, so there is no audio in the container
for any route to reach.

Same origin means the browser never makes a cross-origin request, so the
deployed instance needs no CORS allowlist at all.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.staticfiles import StaticFiles

from backend.api.app import app

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
