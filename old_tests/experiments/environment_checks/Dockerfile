FROM python:3.10.16-slim-bookworm@sha256:f9fd9a142c9e3bc54d906053b756eb7e7e386ee1cf784d82c251cf640c502512

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MPLBACKEND=Agg \
    HF_HOME=/models/huggingface \
    SENTENCE_TRANSFORMERS_HOME=/models/sentence-transformers \
    TOKENIZERS_PARALLELISM=false \
    DBOT_API_ONLY=1 \
    ANONYMIZED_TELEMETRY=false

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libgomp1 libmagic1 \
    && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir pip==24.3.1 setuptools==75.3.0 wheel==0.45.1
RUN python -m pip install --no-cache-dir torch==2.1.0+cpu --index-url https://download.pytorch.org/whl/cpu
COPY requirements-reproduction.lock.txt /tmp/requirements-reproduction.lock.txt
RUN python -m pip install --no-cache-dir -r /tmp/requirements-reproduction.lock.txt \
    && python -m pip check

WORKDIR /workspace
