package io.livecut.storage;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import io.livecut.video.VideoApiException;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.Base64;
import java.util.HexFormat;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.http.HttpStatus;

class OssObjectsTests {
    @TempDir Path directory;

    @Test
    void sdkStreamsPrivateObjectAndSupportsImmutableRetryAndExactRange() throws Exception {
        byte[] payload = {1, 2, 3, 4, 5, 6};
        String sha = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(payload));
        String md5 = Base64.getEncoder().encodeToString(MessageDigest.getInstance("MD5").digest(payload));
        var written = new AtomicReference<byte[]>();
        var declaredSha = new AtomicReference<String>();
        var put = new AtomicReference<com.sun.net.httpserver.Headers>();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            try (exchange) {
                if (!"/test-bucket/private/videos/video.mp4".equals(exchange.getRequestURI().getPath())) {
                    sendError(exchange, 404, "NoSuchKey");
                    return;
                }
                var response = exchange.getResponseHeaders();
                response.set("Content-Type", "video/mp4");
                response.set("Last-Modified", "Fri, 04 Dec 2026 08:00:00 GMT");
                response.set("ETag", "\"0123456789abcdef0123456789abcdef\"");
                response.set("x-oss-request-id", "test-request");
                switch (exchange.getRequestMethod()) {
                    case "PUT" -> {
                        put.set(exchange.getRequestHeaders());
                        byte[] body = exchange.getRequestBody().readAllBytes();
                        if (!written.compareAndSet(null, body)) {
                            sendError(exchange, 409, "FileAlreadyExists");
                            return;
                        }
                        declaredSha.set(exchange.getRequestHeaders().getFirst("x-oss-meta-sha256"));
                        exchange.sendResponseHeaders(200, -1);
                    }
                    case "HEAD" -> {
                        if (written.get() == null) {
                            exchange.sendResponseHeaders(404, -1);
                            return;
                        }
                        response.set("Content-Length", Integer.toString(written.get().length));
                        response.set("x-oss-meta-sha256", declaredSha.get());
                        exchange.sendResponseHeaders(200, -1);
                    }
                    case "GET" -> {
                        var requestedRange = exchange.getRequestHeaders().getFirst("Range");
                        byte[] body = written.get();
                        response.set("x-oss-meta-sha256", declaredSha.get());
                        if ("bytes=1-2".equals(requestedRange)) {
                            response.set("Content-Range", "bytes 1-2/" + body.length);
                            byte[] partial = Arrays.copyOfRange(body, 1, 3);
                            exchange.sendResponseHeaders(206, partial.length);
                            exchange.getResponseBody().write(partial);
                        } else {
                            exchange.sendResponseHeaders(200, body.length);
                            exchange.getResponseBody().write(body);
                        }
                    }
                    default -> exchange.sendResponseHeaders(405, -1);
                }
            }
        });
        server.start();
        var objects = new OssObjects("oss", "cn-hangzhou", "test-bucket",
                "http://127.0.0.1:" + server.getAddress().getPort(), "private", "fixture-id", "fixture-secret", "");
        try {
            Path video = Files.write(directory.resolve("clip.mp4"), payload);
            String key = "videos/video.mp4";
            objects.put(key, video, "video/mp4", sha);
            assertThat(written.get()).isEqualTo(payload);
            assertThat(put.get().getFirst("Authorization")).startsWith("OSS4-HMAC-SHA256");
            assertThat(put.get().getFirst("x-oss-forbid-overwrite")).isEqualTo("true");
            assertThat(put.get().getFirst("x-oss-object-acl")).isNull();
            assertThat(put.get().getFirst("Content-MD5")).isEqualTo(md5);
            assertThat(declaredSha.get()).isEqualTo(sha);
            assertThat(objects.size(key, sha)).isEqualTo(payload.length);
            objects.put(key, video, "video/mp4", sha);
            try (var full = objects.open(key, null, sha, payload.length);
                 var partial = objects.open(key, "bytes=1-2", sha, payload.length)) {
                assertThat(full.readAllBytes()).isEqualTo(payload);
                assertThat(partial.readAllBytes()).containsExactly(2, 3);
            }
            assertThatThrownBy(() -> objects.open(key, null, "0".repeat(64), payload.length))
                    .isInstanceOfSatisfying(VideoApiException.class,
                            failure -> assertThat(failure.getStatus()).isEqualTo(HttpStatus.CONFLICT));
            assertThatThrownBy(() -> objects.open(key, "bytes=3-4"))
                    .isInstanceOfSatisfying(VideoApiException.class,
                            failure -> assertThat(failure.getStatus()).isEqualTo(HttpStatus.SERVICE_UNAVAILABLE));
            assertThatThrownBy(() -> objects.open("videos/missing.mp4", null))
                    .isInstanceOfSatisfying(VideoApiException.class,
                            failure -> assertThat(failure.getStatus()).isEqualTo(HttpStatus.NOT_FOUND));
            Files.write(video, new byte[]{6, 5, 4, 3, 2, 1});
            assertThatThrownBy(() -> objects.put(key, video, "video/mp4"))
                    .isInstanceOfSatisfying(VideoApiException.class,
                            failure -> assertThat(failure.getStatus()).isEqualTo(HttpStatus.CONFLICT));
            assertThat(written.get()).isEqualTo(payload);
        } finally {
            objects.close();
            server.stop(0);
        }
    }

    @Test
    void localModeNeedsNoCredentialsAndMalformedOssConfigurationFailsClosed() {
        assertThat(new OssObjects("local", "", "", "", "", "", "", "").enabled()).isFalse();
        assertThatThrownBy(() -> new OssObjects("oss", "cn-hangzhou", "test-bucket",
                "http://oss-cn-hangzhou.aliyuncs.com", "private", "fixture-id", "fixture-secret", ""))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> new OssObjects("oss", "cn-hangzhou", "test-bucket",
                "", "private", "", "", ""))
                .isInstanceOf(IllegalArgumentException.class);
    }

    private static void sendError(HttpExchange exchange, int status, String code) throws IOException {
        byte[] bytes = ("<Error><Code>" + code + "</Code><Message>Storage error</Message>"
                + "<RequestId>test-request</RequestId></Error>").getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", "application/xml");
        exchange.sendResponseHeaders(status, bytes.length);
        exchange.getResponseBody().write(bytes);
    }
}
