# Base image pinned by digest (python:3.12-slim, resolved 2026-12-11).
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

# Debian security updates (the pinned base can lag), and expat, which the rasterio GDAL wheel links.
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends libexpat1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.lock /code/requirements.lock
RUN pip install --require-hashes --only-binary=:all: -r /code/requirements.lock

COPY src /code/src
ENV PYTHONPATH=/code/src

COPY NOTICE /code/NOTICE
COPY --chmod=755 run.sh /tapis/run.sh

RUN useradd --create-home --uid 10001 model
USER model
WORKDIR /work
ENTRYPOINT ["/tapis/run.sh"]
