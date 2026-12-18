FROM python:3.11-slim

# Compatible with BOTH Hugging Face Spaces (Docker SDK, port 7860, non-root UID 1000)
# and Render (injects $PORT automatically at runtime).
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HUB_DISABLE_SYMLINKS_WARNING=1 \
    HF_HOME=/tmp/hf_cache \
    XDG_CACHE_HOME=/tmp/.cache \
    MPLCONFIGDIR=/tmp/matplotlib \
    PORT=7860

# System libraries required by Docling, pypdfium2, and opencv-python-headless
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user (UID 1000) required by Hugging Face Spaces
RUN useradd -m -u 1000 user

WORKDIR /app

# Install CPU-only PyTorch first to minimize image size and RAM footprint
RUN pip install --upgrade pip && \
    pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision

COPY requirements.txt .
RUN pip install -r requirements.txt

# Copy runtime application code (secrets & local artifacts excluded via .dockerignore)
COPY --chown=user:user app.py config.py guardrails.py parser.py pipeline.py retrieval.py schemas.py verifier.py ./
COPY --chown=user:user static/ ./static/

RUN mkdir -p /app/uploads /tmp/hf_cache /tmp/.cache /tmp/matplotlib && \
    chown -R user:user /app /tmp/hf_cache /tmp/.cache /tmp/matplotlib

USER user

EXPOSE 7860

CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-7860}"]
