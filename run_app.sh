#!/bin/bash
set -e

echo "Starting backend..."
uvicorn src.esm_automator.api.routes:app --host 0.0.0.0 --port 8000 &
BACKEND_PID=$!

trap "kill $BACKEND_PID" EXIT

echo "Waiting for backend port 8000 to open..."
while ! timeout 1 bash -c "echo > /dev/tcp/127.0.0.1/8000" 2>/dev/null; do
  sleep 0.5
done
echo "Backend is up!"

echo "Starting frontend..."
PYTHONPATH=. streamlit run src/esm_automator/ui/app.py --server.address=0.0.0.0
