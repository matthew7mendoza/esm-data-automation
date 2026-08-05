#!/bin/bash
set -e

DOCKERHUB_USER="matthew7mendoza"
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_PORT="${FRONTEND_PORT:-8501}"
HOST_PORT="${HOST_PORT:-${FRONTEND_PORT}}"
IMAGE_NAME="docker.io/${DOCKERHUB_USER}/esm-form-automation:latest"

echo "Building image..."
podman build -t "${IMAGE_NAME}" .

echo "Pushing to Docker Hub..."
podman push "${IMAGE_NAME}"

echo "Creating pod..."
podman pod rm -f esm_pod 2>/dev/null || true
podman pod create --name esm_pod -p "${HOST_PORT}:${FRONTEND_PORT}"

echo "Starting backend on port ${BACKEND_PORT}..."
podman run -d --pod esm_pod --name esm_backend \
  -v ./data:/app/data:Z \
  -v ./config:/app/config:Z \
  -e ESM_DATA_DIR=data \
  -e ESM_CONFIG_DIR=config \
  "${IMAGE_NAME}" uvicorn src.esm_automator.api.routes:app --host 127.0.0.1 --port "${BACKEND_PORT}"

echo "Starting frontend on port ${FRONTEND_PORT}..."
podman run -d --pod esm_pod --name esm_frontend \
  -e "ESM_BACKEND_URL=http://127.0.0.1:${BACKEND_PORT}" \
  "${IMAGE_NAME}" streamlit run src/esm_automator/ui/app.py \
    --server.address=0.0.0.0 \
    --server.port="${FRONTEND_PORT}"

echo "Done. UI: http://localhost:${HOST_PORT}"
