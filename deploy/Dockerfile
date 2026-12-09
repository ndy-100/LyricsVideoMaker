# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/tmp/hf-cache \
    TORCH_HOME=/tmp/torch-cache \
    XDG_CACHE_HOME=/tmp/xdg-cache \
    MPLCONFIGDIR=/tmp/mpl \
    S2V_RUNS_DIR=/tmp/s2v-runs

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libgomp1 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# CPU-only torch first, so demucs does not pull the CUDA wheel.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY s2v ./s2v
COPY web ./web
COPY s2v_web.py .

RUN mkdir -p /tmp/s2v-runs /tmp/hf-cache
EXPOSE 8765
CMD ["python", "s2v_web.py", "--no-browser", "--host", "0.0.0.0", "--port", "8765"]
