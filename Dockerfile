FROM python:3.11-slim-bookworm

WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY requirements-runtime.lock /tmp/requirements-runtime.lock
RUN python -m pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu "torch==2.9.1+cpu" \
    && sed -e '/^pywin32==/d' -e '/^torch==/d' -e '/^pymupdf @ file:/d' /tmp/requirements-runtime.lock > /tmp/requirements-linux.lock \
    && python -m pip install --no-cache-dir -r /tmp/requirements-linux.lock \
    && python -m pip install --no-cache-dir "pymupdf==1.26.7"

COPY pyproject.toml README.md ./
COPY src ./src
COPY scripts ./scripts

ENV PYTHONPATH=/app/src \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    PYTHONUNBUFFERED=1

CMD ["sh", "-c", "python -m maintidoc migrate && python scripts/index_default_manual.py && uvicorn maintidoc.web:app --host 0.0.0.0 --port 8765 --ws-max-size 31457280"]
