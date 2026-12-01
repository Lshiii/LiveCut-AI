# syntax=docker/dockerfile:1
FROM node:24.14.1-bookworm-slim@sha256:b506e7321f176aae77317f99d67a24b272c1f09f1d10f1761f2773447d8da26c AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY frontend/env.d.ts frontend/index.html frontend/vite.config.ts frontend/tsconfig*.json ./
COPY frontend/src ./src
COPY frontend/public ./public
RUN npm run build

FROM eclipse-temurin:21-jdk-jammy@sha256:d8f38a1b0dd10ea48bfdd161614157d29ef6154ca86371446dcd54cadcda8faf AS java-build
# The Maven Wrapper can use wget and tar from the pinned JDK image.
WORKDIR /build/backend-java
COPY --chmod=0755 backend-java/mvnw ./mvnw
COPY backend-java/pom.xml ./
COPY backend-java/.mvn/wrapper/maven-wrapper.properties ./.mvn/wrapper/maven-wrapper.properties
COPY backend-java/src/main ./src/main
COPY backend-java/tools/buildvalidate/WorkbenchDistValidator.java ./tools/buildvalidate/
COPY --from=frontend /build/frontend/dist /build/frontend/dist
RUN --mount=type=cache,target=/root/.m2 \
    ./mvnw --batch-mode --no-transfer-progress -Pworkbench -Dmaven.test.skip=true package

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
RUN --mount=type=cache,target=/root/.cache/uv UV_LINK_MODE=copy \
    uv sync --locked --no-dev --python /usr/local/bin/python3.11

COPY contracts/*.schema.json ./contracts/
COPY --from=java-build /build/backend-java/target-workbench/livecut-backend-*.jar ./livecut-workbench.jar
RUN install -d -m 0700 -o 10001 -g 10001 /app/data /app/data/storage /app/data/journals
ENV HOME=/tmp
EXPOSE 8080

FROM runtime AS workbench
RUN --mount=type=cache,target=/root/.cache/uv UV_CACHE_DIR=/root/.cache/uv UV_LINK_MODE=copy \
    uv sync --locked --no-dev --extra source-import --python /usr/local/bin/python3.11
USER 10001:10001

FROM runtime AS demo
COPY scripts/demo-workbench.py ./scripts/
USER 10001:10001
ENTRYPOINT ["/app/.venv/bin/python", "scripts/demo-workbench.py", "--jar", "/app/livecut-workbench.jar", "--compose", "--no-browser"]
