# syntax=docker/dockerfile:1
FROM node:24.14.1-bookworm-slim@sha256:b506e7321f176aae77317f99d67a24b272c1f09f1d10f1761f2773447d8da26c AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY frontend/env.d.ts frontend/index.html frontend/vite.config.ts frontend/tsconfig*.json ./
COPY frontend/src ./src
COPY frontend/public ./public
COPY frontend/preview/public/sample/lesson.mp4 frontend/preview/public/sample/lesson.srt ./preview/public/sample/
RUN npm run build

FROM eclipse-temurin:21-jdk-jammy@sha256:d8f38a1b0dd10ea48bfdd161614157d29ef6154ca86371446dcd54cadcda8faf AS java-build
WORKDIR /build/backend-java
COPY backend-java/.mvn/wrapper/maven-wrapper.properties /tmp/maven-wrapper.properties
# Use the same Maven Central mirror as dependency resolution, with the upstream hosts as fallbacks.
RUN set -eu; \
    version=3.10.0; \
    artifact="org/apache/maven/apache-maven/$version"; \
    central="https://repo.maven.apache.org/maven2/$artifact"; \
    grep -Fxq "distributionUrl=$central/apache-maven-$version-bin.zip" /tmp/maven-wrapper.properties \
        || { echo 'The Docker Maven version does not match the Maven Wrapper distribution.' >&2; exit 1; }; \
    archive="apache-maven-$version-bin.tar.gz"; \
    checksum=908b1501bfb420bf7c8affb855534a9c407fd6099367bfb9f2f2dcb8e9799102bffb84518cde74c679bd76870247c6528683abdd620581bffa90f95d92d175aa; \
    for mirror in "https://maven-central.storage-download.googleapis.com/maven2/$artifact" \
        "$central" "https://archive.apache.org/dist/maven/maven-3/$version/binaries"; do \
        echo "Downloading Maven $version from $mirror"; \
        if timeout 45s wget --no-verbose --timeout=15 --tries=2 --waitretry=2 --retry-on-http-error=429,500,502,503,504 \
            -O "/tmp/$archive" "$mirror/$archive"; then \
            if ! printf '%s  %s\n' "$checksum" "/tmp/$archive" | sha512sum --check; then \
                echo "Maven archive checksum mismatch from $mirror" >&2; \
                continue; \
            fi; \
            mkdir -p /opt/maven; \
            tar -xzf "/tmp/$archive" -C /opt/maven --strip-components=1; \
            rm "/tmp/$archive" /tmp/maven-wrapper.properties; \
            exit 0; \
        else \
            echo "Maven archive download failed from $mirror (exit $?)" >&2; \
        fi; \
    done; \
    echo 'Could not obtain the pinned Maven distribution from any configured host.' >&2; exit 1
COPY backend-java/pom.xml ./
COPY backend-java/src/main ./src/main
COPY backend-java/tools/buildvalidate/WorkbenchDistValidator.java ./tools/buildvalidate/
COPY --from=frontend /build/frontend/dist /build/frontend/dist
COPY infra/maven-container-settings.xml /tmp/maven-settings.xml
RUN --mount=type=cache,target=/root/.m2 \
    /opt/maven/bin/mvn --settings /tmp/maven-settings.xml --batch-mode --no-transfer-progress \
        -Pworkbench -Dmaven.test.skip=true package

FROM scratch AS workbench-prebuilt
COPY --from=java-build /build/backend-java/target-workbench/livecut-backend-*.jar /livecut-workbench.jar

FROM eclipse-temurin:21-jre-jammy@sha256:a1f290685211bdddc1bae17d9de360807e6e2c21db84111d9420416786905e9c AS java-runtime
FROM ghcr.io/astral-sh/uv:0.13.5@sha256:32a7bb39b496babbd997b0a39a4d66c126bdaf5661b302bf6f06abda8deca6ff AS uv

FROM python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1 AS runtime
RUN sed -i 's|^URIs: http://deb.debian.org/|URIs: https://deb.debian.org/|' /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=20 update --error-on=any \
    && apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=20 install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY --from=java-runtime /opt/java/openjdk /opt/java/openjdk
COPY --from=uv /uv /usr/local/bin/uv

ENV JAVA_HOME=/opt/java/openjdk \
    PATH="/opt/java/openjdk/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY worker-python/src/livecut ./worker-python/src/livecut
COPY contracts/*.schema.json ./contracts/
COPY frontend/preview/public/sample/lesson.mp4 frontend/preview/public/sample/lesson.srt ./frontend/preview/public/sample/
RUN --mount=type=cache,target=/root/.cache/uv UV_LINK_MODE=copy \
    uv sync --locked --no-dev --python /usr/local/bin/python3.11

COPY --from=workbench-prebuilt /livecut-workbench.jar ./livecut-workbench.jar
RUN install -d -m 0700 -o 10001 -g 10001 /app/data /app/data/storage /app/data/journals
ENV HOME=/tmp
EXPOSE 8080

FROM runtime AS workbench
ARG LIVECUT_WORKBENCH_ARTIFACT_SHA256=
RUN if [ -n "$LIVECUT_WORKBENCH_ARTIFACT_SHA256" ]; then \
        printf '%s  /app/livecut-workbench.jar\n' "$LIVECUT_WORKBENCH_ARTIFACT_SHA256" | sha256sum --check; \
    fi
ARG LIVECUT_WORKBENCH_OCR=0
RUN --mount=type=cache,target=/root/.cache/uv \
    export UV_CACHE_DIR=/root/.cache/uv UV_LINK_MODE=copy; \
    case "$LIVECUT_WORKBENCH_OCR" in \
        0) uv sync --locked --no-dev --extra source-import --python /usr/local/bin/python3.11 ;; \
        1) uv sync --locked --no-dev --extra source-import --extra ocr --python /usr/local/bin/python3.11 ;; \
        *) echo 'LIVECUT_WORKBENCH_OCR must be 0 or 1.' >&2; exit 1 ;; \
    esac
USER 10001:10001
RUN if [ "$LIVECUT_WORKBENCH_OCR" = 1 ]; then \
        /app/.venv/bin/python -c 'from livecut.ocr_cache import default_runtime_identity; default_runtime_identity()'; \
    fi

FROM python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1 AS whisper-build
RUN sed -i 's|^URIs: http://deb.debian.org/|URIs: https://deb.debian.org/|' /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=20 update --error-on=any \
    && apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=20 install -y --no-install-recommends build-essential cmake curl \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build/whisper
COPY infra/build-whisper.sh /tmp/build-whisper.sh
RUN sh /tmp/build-whisper.sh

FROM workbench AS workbench-local-asr
COPY --from=whisper-build /out/whisper-cli /usr/local/bin/whisper-cli
COPY --from=whisper-build /out/LICENSE /usr/share/doc/whisper.cpp/LICENSE
COPY --from=whisper-build /out/whisper-cli.sha256 /usr/local/share/livecut/whisper-cli.sha256
RUN whisper-cli --version

# Keep demo as the default target for existing unpinned Compose users.
FROM runtime AS demo
COPY scripts/demo-workbench.py ./scripts/
USER 10001:10001
ENTRYPOINT ["/app/.venv/bin/python", "scripts/demo-workbench.py", "--jar", "/app/livecut-workbench.jar", "--compose", "--no-browser"]
