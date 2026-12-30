ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE} AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

RUN apt-get update && \
    apt-get install -y --no-install-recommends postgresql-client && \
    rm -rf /var/lib/apt/lists/* && \
    groupadd -r appgroup && \
    useradd -r -g appgroup -d /app -s /sbin/nologin appuser && \
    chown appuser:appgroup /app

COPY requirements-runtime.txt constraints-docker.txt ./
EXPOSE 9000
ENTRYPOINT ["./entrypoint.sh"]
# Each worker would allocate another pair of embedding models and DB pools.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "9000", "--workers", "1"]

# Select explicitly for serving. Only include routes, retrieval and migrations.
FROM base AS runtime
RUN mkdir -p /models/fastembed && chown -R appuser:appgroup /models
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install -c constraints-docker.txt -r requirements-runtime.txt && python -m pip check
COPY --chown=appuser:appgroup app/*.py ./app/
COPY --chown=appuser:appgroup app/agent ./app/agent
COPY --chown=appuser:appgroup app/api ./app/api
COPY --chown=appuser:appgroup app/common ./app/common
COPY --chown=appuser:appgroup app/db ./app/db
COPY --chown=appuser:appgroup app/rag/__init__.py ./app/rag/
COPY --chown=appuser:appgroup app/rag/retrieval ./app/rag/retrieval
COPY --chown=appuser:appgroup alembic_corpus ./alembic_corpus
COPY --chown=appuser:appgroup alembic_users ./alembic_users
COPY --chown=appuser:appgroup alembic-*.ini ./
COPY --chown=appuser:appgroup --chmod=755 entrypoint.sh ./
ENV EMBEDDING_THREADS=2 DB_POOL_SIZE=2
USER appuser

# Keep the default target for Compose development and offline tooling.
FROM base AS development
COPY requirements.txt ./
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install -c constraints-docker.txt -r requirements.txt && python -m pip check
COPY --chown=appuser:appgroup . .
COPY --chown=appuser:appgroup --chmod=755 entrypoint.sh ./
USER appuser
