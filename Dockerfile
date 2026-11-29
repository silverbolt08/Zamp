# Production image: one container serves the web app and the API on one port.
# Build from the repository root:  docker build -t vendor-trust-engine .
# (Local development uses docker-compose.yml, which builds api/Dockerfile and runs Vite.)

FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY api/pyproject.toml ./
COPY api/vte ./vte
RUN pip install --no-cache-dir .
COPY api/synth ./synth
COPY api/synth_out ./synth_out
COPY api/eval ./eval
COPY api/scripts ./scripts
COPY --from=web /web/dist ./web_dist
ENV WEB_DIST=/app/web_dist
EXPOSE 8000
# PORT is set by most hosts; 8000 locally.
CMD ["sh", "-c", "uvicorn vte.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
