FROM python:3.11-slim

WORKDIR /app

COPY pyproject.toml README.md ./
COPY sw ./sw

RUN pip install --no-cache-dir -e ".[dev]"

COPY tests ./tests
