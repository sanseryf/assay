# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install from the committed lockfile, not by resolving fresh versions at build time.
RUN pip install --no-cache-dir uv==0.12.5
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev --extra api
ENV PATH="/app/.venv/bin:$PATH"

# Usage:
#   docker run --rm -v "$PWD:/data" assay check /data/batch.ndjson --schema /data/schema.json
ENTRYPOINT ["assay"]
CMD ["--help"]
