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

RUN mkdir -p /app/data /app/videos

# Pre-download YOLO model weights so pipeline starts without internet access
RUN python -c "from ultralytics import YOLO; YOLO('yolo11n.pt')" || true

EXPOSE 8000

# Start the API immediately; run video pipeline in background.
# The API serves live data as the pipeline populates the DB.
# Set SKIP_PIPELINE=true to skip video processing (useful if DB is pre-populated).
CMD ["sh", "-c", "python -m scripts.ingest &\n uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1"]
