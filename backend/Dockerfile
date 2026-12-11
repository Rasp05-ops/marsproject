FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install dependencies first: this layer is reused until requirements.txt changes.
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY . .

# Index the official IITR documents (sources.json) into app/knowledge/corpus.jsonl.
# If the institute site is unreachable the build continues with the bundled seed notes.
RUN python -m app.knowledge.ingest || echo "Document ingest skipped; using seed notes only"

# Run as an unprivileged user.
RUN useradd --create-home --uid 10001 appuser && chown -R appuser /app
USER appuser

EXPOSE 8000

# Default command runs the orchestrator; docker-compose overrides it for each MCP service.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
