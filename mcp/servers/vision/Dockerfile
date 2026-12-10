FROM python:3.12-slim

WORKDIR /app

# System deps: ffmpeg/ffprobe (frame extraction) — not in the base image.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Build context is mcp/ (compose.mcp.yml) so the shared egress guard can be
# bundled from its single source. Paths below are context-relative.

# Python dependencies from pyproject.toml
COPY servers/vision/pyproject.toml .
RUN pip install --no-cache-dir .

# yt-dlp (YouTube downloads) — pip, pinned loosely (updates often)
RUN pip install --no-cache-dir yt-dlp

# Copy application code + the shared egress guard (top-level import name:
# server.py's _load_egress_guard() tries `import egress_guard` first and
# FAILS CLOSED — URL fetching disabled — when it is absent).
COPY servers/vision/server.py .
COPY egress_guard.py .

EXPOSE 8000

CMD ["python", "server.py"]