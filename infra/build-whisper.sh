#!/bin/sh
set -eu

# whisper.cpp v1.8.7. Use a portable CPU build for the image architecture.
curl --fail --silent --show-error --location --retry 2 --max-time 90 \
    https://codeload.github.com/ggml-org/whisper.cpp/tar.gz/48f628a84833905ee4a0658ee6d4a5c915ce1997 \
    --output /tmp/whisper.tar.gz
printf '%s  %s\n' 17c4189d2ba98fedac681dc76944476217008f2c7268784bd519bf069ca37e3a /tmp/whisper.tar.gz | sha256sum --check
tar -xzf /tmp/whisper.tar.gz --strip-components=1
rm /tmp/whisper.tar.gz
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
    -DWHISPER_BUILD_EXAMPLES=ON -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_SERVER=OFF \
    -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF -DGGML_SSE42=OFF -DGGML_AVX=OFF \
    -DGGML_AVX2=OFF -DGGML_BMI2=OFF -DGGML_F16C=OFF -DGGML_FMA=OFF
cmake --build build --target whisper-cli --parallel 2
install -Dm755 build/bin/whisper-cli /out/whisper-cli
install -Dm644 LICENSE /out/LICENSE
sha256sum /out/whisper-cli | cut -d ' ' -f 1 > /out/whisper-cli.sha256
