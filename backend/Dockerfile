# syntax=docker/dockerfile:1.7
# Production & Campus Edge Backend Image for school-erp-saas (Multi-Stage — SCH-LOW-007)
# Includes WeasyPrint (Cairo/Pango/HarfBuzz/Arabic font shaping), PostgreSQL client tools, and OpenSSL.

FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    libffi-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /wheels
COPY requirements.txt /wheels/requirements.txt
RUN pip wheel --wheel-dir=/wheels/dist -r /wheels/requirements.txt


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MEDIA_ROOT=/app/media \
    BACKUP_ROOT=/var/backups/school-erp

# Runtime-only libraries (zero compilers / build-essential in final image)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    libcairo2 \
    libpango-1.0-0 \
    libpangocairo-1.0-0 \
    libpangoft2-1.0-0 \
    libgdk-pixbuf-2.0-0 \
    libffi8 \
    shared-mime-info \
    fontconfig \
    fonts-noto-core \
    fonts-dejavu-core \
    postgresql-client \
    openssl \
    curl \
    ca-certificates \
    && fc-cache -fv \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY --from=builder /wheels/dist /tmp/wheels
COPY requirements.txt /app/requirements.txt
RUN pip install --no-index --find-links=/tmp/wheels -r /app/requirements.txt \
    && rm -rf /tmp/wheels

COPY . /app

# Create persistent directories and run as a non-root service account
RUN groupadd --system appuser \
    && useradd --system --gid appuser --home-dir /app --shell /usr/sbin/nologin appuser \
    && mkdir -p /app/media /var/backups/school-erp /var/lib/eduerp \
    && chown -R appuser:appuser /app /var/backups/school-erp /var/lib/eduerp \
    && chmod 750 /var/backups/school-erp

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/healthz || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4", "--proxy-headers", "--forwarded-allow-ips=127.0.0.1"]
