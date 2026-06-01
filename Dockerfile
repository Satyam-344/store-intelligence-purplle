FROM python:3.11-slim

RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        libgl1 \
        libglib2.0-0 \
        libgomp1 \
        curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml .
RUN pip install --no-cache-dir -e "."

COPY app/ app/
COPY scripts/ scripts/
COPY store_layout.json .

RUN mkdir -p /app/data /app/videos

# Pre-download YOLO model weights so pipeline can run offline
RUN python -c "from ultralytics import YOLO; YOLO('yolo11n.pt')" || true

EXPOSE 8000

# Cloud/demo startup: seed demo data then start API
# Set SKIP_PIPELINE=false + mount videos volume to run real detection
CMD ["sh", "-c", "python scripts/seed_demo.py && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860} --workers 1"]
