# Character-consistency sandbox image. Build context is mithril-backend/ (see
# sandbox/docker-compose.yml), so the prod `app/` package is reused as-is and only the
# sandbox extras are layered on top. Prod's Dockerfile and requirements.txt never see
# anything from sandbox/requirements.txt.
FROM python:3.11

WORKDIR /app

# Same system deps as prod: pyrender/trimesh headless GL + ffmpeg for media handlers.
RUN apt-get update && apt-get install -y \
    libosmesa6-dev libgl1-mesa-dev \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*
ENV PYOPENGL_PLATFORM=osmesa

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && \
    pip install --no-cache-dir --no-deps pyrender>=0.1.45

# Sandbox-only dependencies, installed after prod's so a conflict fails the build here
# instead of silently downgrading something prod relies on.
COPY sandbox/requirements.txt ./sandbox-requirements.txt
RUN pip install --no-cache-dir -r sandbox-requirements.txt

COPY app/ ./app/
COPY scripts/ ./scripts/
COPY sandbox/ ./sandbox/

CMD ["uvicorn", "sandbox.main:app", "--host", "0.0.0.0", "--port", "8000"]
