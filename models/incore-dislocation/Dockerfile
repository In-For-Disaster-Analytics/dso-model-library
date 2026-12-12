# Base image pinned by digest (python:3.12-slim, resolved 2026-12-11).
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 MPLBACKEND=Agg

# Debian security updates (the pinned base can lag), and expat, which the rasterio/fiona GDAL wheels link.
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends libexpat1 \
    && rm -rf /var/lib/apt/lists/*

# pyincore 1.23.0 (MPL-2.0; tag v1.23.0 = commit 9d4a979ecf342d0e3e4e796afd2f2efa828da2bc) and its dependencies,
# every file pinned by hash. requests is imported by pyincore but not declared by it, so it is listed here.
COPY requirements.lock /code/requirements.lock
RUN pip install --require-hashes --only-binary=:all: -r /code/requirements.lock

COPY src /code/src
COPY params /code/params
ENV PYTHONPATH=/code/src
COPY NOTICE /code/NOTICE
COPY --chmod=755 run.sh /tapis/run.sh

RUN useradd --create-home --uid 10001 model
USER model
WORKDIR /work
ENTRYPOINT ["/tapis/run.sh"]
