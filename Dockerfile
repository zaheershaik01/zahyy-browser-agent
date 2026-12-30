# ---- 1. Build the React frontend ----
FROM node:22-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- 2. Python backend with Chromium ----
# Debian 12 (bookworm): the release Playwright's --with-deps installer supports.
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    HOST=0.0.0.0 \
    PORT=7860 \
    FORWARDED_ALLOW_IPS=*

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
# libatomic1 is needed by Playwright's bundled Node driver and is missing from slim images.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && pip install -r backend/requirements.txt \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY backend/ backend/
COPY --from=frontend /app/frontend/dist frontend/dist

# Download the OCR models at build time so the first request is fast.
RUN cd backend && python -c "from app.ocr import warm_up; warm_up()"

# Run as a non-root user (also required by Hugging Face Spaces).
RUN useradd -m -u 1000 zahyy && chown -R zahyy /app /ms-playwright
USER zahyy

EXPOSE 7860
HEALTHCHECK --interval=60s --timeout=10s --start-period=60s \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"7860\")}/api/health', timeout=8)"
WORKDIR /app/backend
CMD ["python", "run.py"]
