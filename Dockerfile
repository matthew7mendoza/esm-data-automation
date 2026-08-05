FROM python:3.12-slim AS builder

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY src/ ./src/

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir .

FROM python:3.12-slim

LABEL org.opencontainers.image.title="ESM Form Automation" \
      org.opencontainers.image.description="Automated ESM data documentation lifecycle using LLMs" \
      org.opencontainers.image.vendor="NOAA GFDL" \
      org.opencontainers.image.version="0.1.0"

RUN groupadd -r appuser && useradd -r -g appuser appuser

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv

COPY . .

RUN chown -R appuser:appuser /app

ENV PATH="/opt/venv/bin:$PATH"
ENV PYTHONPATH=/app

USER appuser
