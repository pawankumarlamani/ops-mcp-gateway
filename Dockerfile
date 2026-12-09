FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app/src" \
    OPS_DB_PATH="/app/data/ops_enterprise.db" \
    OPS_ENVIRONMENT="production"

WORKDIR /app

# Install project dependencies
COPY pyproject.toml .
COPY src/ ./src/
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir .

# Create non-root runtime user and persistent data directory
RUN useradd --create-home --shell /bin/bash opsuser && \
    mkdir -p /app/data && \
    chown -R opsuser:opsuser /app

USER opsuser

# Seed initial operational database inside container image
RUN python -c "from ops_mcp.db import seed_database; seed_database()"

ENTRYPOINT ["python", "-m", "ops_mcp.cli"]
CMD ["--help"]