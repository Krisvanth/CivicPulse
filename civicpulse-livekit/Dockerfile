# Stage 1: Install browser LiveKit SDK
FROM node:20-slim AS frontend-deps
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --registry=https://registry.npmjs.org/

# Stage 2: Python runtime for CivicPulse web UI, FastAPI backend, and LiveKit worker
FROM python:3.12-slim
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY --from=frontend-deps /build/node_modules/livekit-client/dist/livekit-client.umd.js \
    ./node_modules/livekit-client/dist/livekit-client.umd.js

COPY . .

RUN mkdir -p /data

EXPOSE 8080

CMD ["python", "web.py"]
