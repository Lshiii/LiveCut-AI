# syntax=docker/dockerfile:1
FROM python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1 AS base
RUN sed -i 's|^URIs: http://deb.debian.org/|URIs: https://deb.debian.org/|' /etc/apt/sources.list.d/debian.sources

FROM base AS whisper-build
RUN apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=20 update --error-on=any \
    && apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=20 install -y --no-install-recommends \
        build-essential cmake curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build/whisper
COPY infra/build-whisper.sh /tmp/build-whisper.sh
RUN sh /tmp/build-whisper.sh

FROM base
RUN apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=20 update --error-on=any \
    && apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=20 install -y --no-install-recommends ffmpeg libstdc++6 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=whisper-build /out/whisper-cli /usr/local/bin/whisper-cli
COPY --from=whisper-build /out/LICENSE /usr/share/doc/whisper.cpp/LICENSE
COPY scripts/transcribe-local.py ./transcribe-local.py
RUN whisper-cli --version && ffmpeg -version && ffprobe -version && python3 -B transcribe-local.py --help

ENTRYPOINT ["python3", "-B", "/app/transcribe-local.py"]
