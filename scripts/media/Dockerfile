FROM python:3.11-slim-bookworm

WORKDIR /app
COPY scripts/media/requirements.lock /tmp/requirements-media.lock
RUN python -m pip install --no-cache-dir -r /tmp/requirements-media.lock
COPY scripts/media/media.py /app/media.py

ENV HF_HUB_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    ONNX_PROVIDER=CPUExecutionProvider \
    PYTHONUNBUFFERED=1

CMD ["uvicorn", "media:app", "--host", "0.0.0.0", "--port", "8780"]
