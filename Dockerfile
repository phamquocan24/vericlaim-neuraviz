FROM python:3.11-slim

# Default INSTALL_DOCLING=0 builds a lean (~180 MB) low-RAM image for Render Free (512 MB RAM).
# Pass --build-arg INSTALL_DOCLING=1 on high-RAM hosts (>= 2 GB RAM) to include full Docling + PyTorch.
ARG INSTALL_DOCLING=0

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HUB_DISABLE_SYMLINKS_WARNING=1 \
    HF_HOME=/tmp/hf_cache \
    XDG_CACHE_HOME=/tmp/.cache \
    MPLCONFIGDIR=/tmp/matplotlib \
    PARSER_BACKEND=lite \
    PORT=8000

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN useradd -m -u 1000 user

WORKDIR /app

COPY requirements.txt requirements-render.txt ./
RUN pip install --upgrade pip && \
    if [ "$INSTALL_DOCLING" = "1" ]; then \
      pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision && \
      pip install -r requirements.txt; \
    else \
      pip install -r requirements-render.txt; \
    fi

COPY --chown=user:user app.py config.py guardrails.py parser.py pipeline.py retrieval.py schemas.py verifier.py ./
COPY --chown=user:user static/ ./static/
COPY --chown=user:user precomputed_canonical/ ./precomputed_canonical/

RUN mkdir -p /app/uploads /tmp/hf_cache /tmp/.cache /tmp/matplotlib && \
    chown -R user:user /app /tmp/hf_cache /tmp/.cache /tmp/matplotlib

USER user

EXPOSE 8000

CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]
