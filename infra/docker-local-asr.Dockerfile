# syntax=docker/dockerfile:1
FROM python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1 AS base
RUN sed -i 's|^URIs: http://deb.debian.org/|URIs: https://deb.debian.org/|' /etc/apt/sources.list.d/debian.sources

FROM base AS whisper-build
RUN apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=20 update --error-on=any \
    && apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=20 install -y --no-install-recommends \
        build-essential cmake curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build/whisper
# whisper.cpp v1.8.7. Build for the image architecture without host CPU extensions.
RUN curl --fail --silent --show-error --location --retry 2 --max-time 90 \
        https://codeload.github.com/ggml-org/whisper.cpp/tar.gz/48f628a84833905ee4a0658ee6d4a5c915ce1997 \
        --output /tmp/whisper.tar.gz \
    && printf '%s  %s\n' 17c4189d2ba98fedac681dc76944476217008f2c7268784bd519bf069ca37e3a /tmp/whisper.tar.gz \
        | sha256sum --check \
    && tar -xzf /tmp/whisper.tar.gz --strip-components=1 \
    && rm /tmp/whisper.tar.gz \
    && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
        -DWHISPER_BUILD_EXAMPLES=ON -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_SERVER=OFF \
        -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF -DGGML_SSE42=OFF -DGGML_AVX=OFF \
        -DGGML_AVX2=OFF -DGGML_BMI2=OFF -DGGML_F16C=OFF -DGGML_FMA=OFF \
    && cmake --build build --target whisper-cli --parallel 2

FROM base
RUN apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=20 update --error-on=any \
    && apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=20 install -y --no-install-recommends ffmpeg libstdc++6 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=whisper-build /build/whisper/build/bin/whisper-cli /usr/local/bin/whisper-cli
COPY --from=whisper-build /build/whisper/LICENSE /usr/share/doc/whisper.cpp/LICENSE
COPY scripts/transcribe-local.py ./transcribe-local.py
RUN whisper-cli --version && ffmpeg -version && ffprobe -version && python3 -B transcribe-local.py --help

ENTRYPOINT ["python3", "-B", "/app/transcribe-local.py"]
