# syntax=docker/dockerfile:1

# ---- Stage 1: build wheels/venv with build tooling available ----
FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt \
    # The app never installs packages at runtime, so drop the installers.
    && (pip uninstall -y pip setuptools wheel || true)

# ---- Stage 2: minimal runtime, no compilers, non-root ----
FROM python:3.12-slim AS runtime

LABEL org.opencontainers.image.title="sacco-transactions-api" \
      org.opencontainers.image.description="Simulated SACCO transactions API (mock data only)"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

# Pick up Debian security fixes released after the base image was built, and
# remove pip/setuptools from the system Python (not needed at runtime).
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && (python -m pip uninstall -y pip setuptools wheel || true)

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --chown=app:app app ./app

USER 10001:10001
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
