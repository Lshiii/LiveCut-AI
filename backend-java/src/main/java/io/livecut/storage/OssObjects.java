package io.livecut.storage;

import com.aliyun.oss.ClientBuilderConfiguration;
import com.aliyun.oss.ClientException;
import com.aliyun.oss.OSS;
import com.aliyun.oss.OSSClientBuilder;
import com.aliyun.oss.OSSException;
import com.aliyun.oss.common.auth.DefaultCredentialProvider;
import com.aliyun.oss.common.comm.SignVersion;
import com.aliyun.oss.model.GetObjectRequest;
import com.aliyun.oss.model.OSSObject;
import com.aliyun.oss.model.ObjectMetadata;
import com.aliyun.oss.model.PutObjectRequest;
import io.livecut.video.VideoApiException;
import jakarta.annotation.PreDestroy;
import java.io.FilterInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Base64;
import java.util.HexFormat;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Pattern;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;

/** Stores private, immutable media objects. Application keys are relative to its configured prefix. */
@Component
public class OssObjects {
    private static final Logger LOG = LoggerFactory.getLogger(OssObjects.class);
    public static final long MAX_OBJECT_BYTES = 5L << 30;
    private static final Pattern REGION = Pattern.compile("[a-z][a-z0-9-]{1,63}");
    private static final Pattern BUCKET = Pattern.compile("[a-z0-9][a-z0-9-]{1,61}[a-z0-9]");
    private static final Pattern KEY = Pattern.compile("[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*");
    private static final Pattern SHA = Pattern.compile("[0-9a-f]{64}");
    private static final Pattern RANGE = Pattern.compile("bytes=([0-9]{1,19})-([0-9]{1,19})");
    private static final String SHA_METADATA = "sha256";
    private final OSS client;
    private final String bucket;
    private final String prefix;

    @Autowired
    public OssObjects(@Value("${LIVECUT_STORAGE_MODE:local}") String mode,
                      @Value("${LIVECUT_OSS_REGION:}") String region,
                      @Value("${LIVECUT_OSS_BUCKET:}") String bucket,
                      @Value("${LIVECUT_OSS_ENDPOINT:}") String endpoint,
                      @Value("${LIVECUT_OSS_PREFIX:livecut}") String prefix,
                      @Value("${OSS_ACCESS_KEY_ID:}") String accessKeyId,
                      @Value("${OSS_ACCESS_KEY_SECRET:}") String accessKeySecret,
                      @Value("${OSS_SESSION_TOKEN:${OSS_SECURITY_TOKEN:}}") String sessionToken) {
        this.bucket = bucket;
        this.prefix = prefix;
        switch (mode.strip().toLowerCase(Locale.ROOT)) {
            case "local" -> client = null;
            case "oss" -> {
                if (!REGION.matcher(region).matches() || !BUCKET.matcher(bucket).matches()
                        || !validKey(prefix, 256) || accessKeyId.isBlank() || accessKeySecret.isBlank()) {
                    throw new IllegalArgumentException("OSS mode requires a valid region, bucket, key prefix and credentials");
                }
                URI uri = endpoint(endpoint, region);
                var configuration = new ClientBuilderConfiguration();
                configuration.setSignatureVersion(SignVersion.V4);
                configuration.setConnectionTimeout(10_000);
                configuration.setConnectionRequestTimeout(10_000);
                configuration.setSocketTimeout(60_000);
                configuration.setMaxErrorRetry(1);
                configuration.setRedirectEnable(false);
                configuration.setCrcCheckEnabled(true);
                configuration.setSupportCname(false);
                configuration.setSLDEnabled(loopback(uri));
                var credentials = sessionToken.isBlank()
                        ? new DefaultCredentialProvider(accessKeyId, accessKeySecret)
                        : new DefaultCredentialProvider(accessKeyId, accessKeySecret, sessionToken);
                client = OSSClientBuilder.create().endpoint(uri.toString()).region(region)
                        .credentialsProvider(credentials).clientConfiguration(configuration).build();
            }
            default -> throw new IllegalArgumentException("LIVECUT_STORAGE_MODE must be local or oss");
        }
    }

    public boolean enabled() { return client != null; }

    @PreDestroy
    void close() {
        if (enabled()) client.shutdown();
    }

    public void put(String key, Path path, String contentType) {
        put(key, path, contentType, null);
    }

    public void put(String key, Path path, String contentType, String expectedSha256) {
        String objectKey = objectKey(key);
        if (expectedSha256 != null && !SHA.matcher(expectedSha256).matches()) throw invalidKey();
        if (!"video/mp4".equals(contentType)) {
            throw new IllegalArgumentException("OSS media objects must use video/mp4");
        }
        FileIdentity identity = identify(path);
        if (expectedSha256 != null && !expectedSha256.equals(identity.sha256())) throw conflict();
        var metadata = new ObjectMetadata();
        metadata.setContentType(contentType);
        metadata.setContentLength(identity.size());
        metadata.setContentMD5(identity.md5());
        metadata.addUserMetadata(SHA_METADATA, identity.sha256());
        metadata.setHeader("x-oss-forbid-overwrite", "true");
        try {
            try {
                verifyExisting(metadata(objectKey), identity);
                return;
            } catch (VideoApiException failure) {
                if (failure.getStatus() != HttpStatus.NOT_FOUND) throw failure;
            }
            client.putObject(new PutObjectRequest(bucket, objectKey, path.toFile(), metadata));
        } catch (OSSException failure) {
            if (!"FileAlreadyExists".equals(failure.getErrorCode())) throw providerFailure("PUT", failure.getErrorCode());
            verifyExisting(metadata(objectKey), identity);
        } catch (ClientException failure) {
            throw providerFailure("PUT", failure.getErrorCode());
        }
    }

    public long size(String key) { return size(key, null); }

    public long size(String key, String expectedSha256) {
        ObjectMetadata metadata = metadata(objectKey(key));
        if (expectedSha256 != null && !expectedSha256.equals(metadataSha256(metadata))) {
            throw conflict();
        }
        if (metadata.getContentLength() <= 0) throw unavailable();
        return metadata.getContentLength();
    }

    /** Caller owns the returned stream. Range must already be resolved against the expected object length. */
    public InputStream open(String key, String range) {
        return open(key, range, null, -1);
    }

    public InputStream open(String key, String range, String expectedSha256, long expectedTotalLength) {
        var request = new GetObjectRequest(bucket, objectKey(key));
        long expectedLength = -1;
        String expectedRange = null;
        if (range != null) {
            var matcher = RANGE.matcher(range);
            if (!matcher.matches()) throw invalidRange();
            try {
                long start = Long.parseLong(matcher.group(1));
                long end = Long.parseLong(matcher.group(2));
                if (end < start || end >= MAX_OBJECT_BYTES) throw invalidRange();
                request.setRange(start, end);
                request.addHeader("x-oss-range-behavior", "standard");
                expectedLength = end - start + 1;
                expectedRange = "bytes " + start + "-" + end + "/";
            } catch (NumberFormatException failure) {
                throw invalidRange();
            }
        }
        try {
            OSSObject object = client.getObject(request);
            long length = object.getObjectMetadata().getContentLength();
            int status = object.getResponse().getStatusCode();
            String contentRange = object.getResponse().getHeaders().entrySet().stream()
                    .filter(header -> "Content-Range".equalsIgnoreCase(header.getKey()))
                    .map(Map.Entry::getValue).findFirst().orElse(null);
            if (expectedSha256 != null && !expectedSha256.equals(metadataSha256(object.getObjectMetadata()))) {
                abort(object);
                throw conflict();
            }
            if (expectedTotalLength >= 0 && (range == null ? length != expectedTotalLength
                    : !(expectedRange + expectedTotalLength).equals(contentRange))) {
                abort(object);
                throw conflict();
            }
            if (length <= 0 || (range == null ? status != 200 : status != 206 || length != expectedLength
                    || contentRange == null || !contentRange.startsWith(expectedRange))) {
                abort(object);
                throw unavailable();
            }
            // Aborting a partially consumed body avoids draining a large object after a browser seek.
            return new FilterInputStream(object.getObjectContent()) {
                private long remaining = length;
                private boolean closed;

                @Override
                public int read() throws IOException {
                    int value = super.read();
                    if (value >= 0) remaining--;
                    return value;
                }

                @Override
                public int read(byte[] buffer, int offset, int count) throws IOException {
                    int read = super.read(buffer, offset, count);
                    if (read > 0) remaining -= read;
                    return read;
                }

                @Override
                public long skip(long count) throws IOException {
                    long skipped = super.skip(count);
                    remaining -= skipped;
                    return skipped;
                }

                @Override
                public void close() throws IOException {
                    if (closed) return;
                    closed = true;
                    if (remaining > 0) object.forcedClose();
                    else object.close();
                }
            };
        } catch (OSSException failure) {
            throw readFailure("GET", failure);
        } catch (ClientException failure) {
            throw providerFailure("GET", failure.getErrorCode());
        }
    }

    private ObjectMetadata metadata(String objectKey) {
        try {
            return client.getObjectMetadata(bucket, objectKey);
        } catch (OSSException failure) {
            throw readFailure("HEAD", failure);
        } catch (ClientException failure) {
            throw providerFailure("HEAD", failure.getErrorCode());
        }
    }

    private String objectKey(String key) {
        if (!enabled()) throw new IllegalStateException("OSS object storage is disabled");
        if (!validKey(key, 512)) throw invalidKey();
        return prefix + "/" + key;
    }

    private static boolean validKey(String value, int maxLength) {
        if (value == null || value.length() > maxLength || !KEY.matcher(value).matches()) return false;
        for (String part : value.split("/")) {
            if (part.equals(".") || part.equals("..")) return false;
        }
        return true;
    }

    private static URI endpoint(String endpoint, String region) {
        URI value;
        try {
            value = URI.create(endpoint.isBlank() ? "https://oss-" + region + ".aliyuncs.com" : endpoint);
        } catch (IllegalArgumentException failure) {
            throw new IllegalArgumentException("Invalid OSS endpoint configuration");
        }
        if (value.getHost() == null || value.getUserInfo() != null || value.getRawQuery() != null
                || value.getFragment() != null || !value.getPath().isEmpty() && !value.getPath().equals("/")
                || !("https".equals(value.getScheme()) || "http".equals(value.getScheme()) && loopback(value))) {
            throw new IllegalArgumentException("OSS endpoint must be an HTTPS origin (HTTP is accepted only on loopback)");
        }
        return value;
    }

    private static boolean loopback(URI uri) {
        return "127.0.0.1".equals(uri.getHost()) || "localhost".equalsIgnoreCase(uri.getHost())
                || "[::1]".equals(uri.getHost());
    }

    private record FileIdentity(long size, String sha256, String md5) {}

    private static void verifyExisting(ObjectMetadata existing, FileIdentity expected) {
        if (existing.getContentLength() != expected.size()
                || !expected.sha256().equals(metadataSha256(existing))) throw conflict();
    }

    private static String metadataSha256(ObjectMetadata metadata) {
        String sha256 = metadata.getUserMetadata().get(SHA_METADATA);
        if (sha256 != null) return sha256;
        // The SDK only strips lowercase x-oss-meta-; HTTP header names are case-insensitive.
        for (var header : metadata.getRawMetadata().entrySet()) {
            if ("x-oss-meta-sha256".equalsIgnoreCase(header.getKey()) && header.getValue() instanceof String value) {
                return value;
            }
        }
        return null;
    }

    private static FileIdentity identify(Path path) {
        if (!Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) throw unavailable();
        MessageDigest sha = digest("SHA-256");
        MessageDigest md5 = digest("MD5");
        try (InputStream input = Files.newInputStream(path, LinkOption.NOFOLLOW_LINKS)) {
            long expected = Files.size(path);
            if (expected > MAX_OBJECT_BYTES) throw tooLarge();
            long size = 0;
            byte[] buffer = new byte[128 * 1024];
            int count;
            while ((count = input.read(buffer)) != -1) {
                size += count;
                if (size > MAX_OBJECT_BYTES) throw tooLarge();
                sha.update(buffer, 0, count);
                md5.update(buffer, 0, count);
            }
            if (size != expected || size == 0) throw unavailable();
            return new FileIdentity(size, HexFormat.of().formatHex(sha.digest()),
                    Base64.getEncoder().encodeToString(md5.digest()));
        } catch (IOException failure) {
            throw unavailable();
        }
    }

    private static MessageDigest digest(String algorithm) {
        try { return MessageDigest.getInstance(algorithm); }
        catch (NoSuchAlgorithmException failure) { throw new IllegalStateException("Required JDK digest provider is unavailable"); }
    }

    private static void abort(OSSObject object) {
        try { object.forcedClose(); } catch (IOException ignored) { /* body cannot be delivered */ }
    }

    private static VideoApiException readFailure(String operation, OSSException failure) {
        if ("NoSuchKey".equals(failure.getErrorCode()) || "NotFound".equals(failure.getErrorCode())) {
            return new VideoApiException(HttpStatus.NOT_FOUND, "OSS_OBJECT_NOT_FOUND", "Media object is missing from OSS");
        }
        return providerFailure(operation, failure.getErrorCode());
    }

    private static VideoApiException providerFailure(String operation, String code) {
        LOG.warn("OSS {} failed ({})", operation,
                code != null && code.matches("[A-Za-z][A-Za-z0-9_-]{0,63}") ? code : "Unknown");
        return unavailable();
    }

    private static VideoApiException unavailable() {
        return new VideoApiException(HttpStatus.SERVICE_UNAVAILABLE, "OSS_STORAGE_UNAVAILABLE", "OSS media storage is unavailable");
    }

    private static VideoApiException invalidKey() {
        return new VideoApiException(HttpStatus.BAD_REQUEST, "INVALID_STORAGE_KEY", "Invalid media object reference");
    }

    private static VideoApiException invalidRange() {
        return new VideoApiException(HttpStatus.REQUESTED_RANGE_NOT_SATISFIABLE, "INVALID_RANGE", "Invalid media object byte range");
    }

    private static VideoApiException conflict() {
        return new VideoApiException(HttpStatus.CONFLICT, "OSS_OBJECT_CONFLICT", "Media object bytes conflict with their immutable reference");
    }

    private static VideoApiException tooLarge() {
        return new VideoApiException(HttpStatus.PAYLOAD_TOO_LARGE, "OSS_OBJECT_TOO_LARGE", "Media exceeds the OSS upload size limit");
    }
}
