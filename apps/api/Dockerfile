FROM python:3.12-slim

WORKDIR /app

# System deps for psycopg[binary]/asyncpg wheels and building any packages
# that need compilation — kept minimal, removed from the final layer.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml requirements.lock ./
COPY app ./app
COPY alembic.ini ./
COPY alembic ./alembic

# requirements.lock pins every package to the versions the test suite ran
# against, so a rebuild can't silently pull a new (untested) release.
RUN pip install --no-cache-dir -c requirements.lock -e .

# Railway injects $PORT at runtime; never hardcode a port here.
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
