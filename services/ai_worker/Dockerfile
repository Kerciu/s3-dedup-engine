FROM python:3.12.16-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.10.11 /uv /bin/uv

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    HF_HOME=/opt/huggingface \
    HF_HUB_DISABLE_TELEMETRY=1 \
    HF_HUB_DISABLE_SYMLINKS_WARNING=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Install exactly the versions pinned in uv.lock, the same ones the host
# notebooks use; torch comes from the CPU index declared in pyproject.toml.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Download the pinned SSCD weights at build time; load() checks their SHA-256.
COPY const ./const
COPY logger.py imaging.py ./
COPY embeddings ./embeddings
RUN python -c "from embeddings.sscd import get_embedder; get_embedder().load()"

COPY . .

EXPOSE 50051
ENTRYPOINT ["python", "main.py"]
