package io.livecut.storage;

import io.livecut.video.VideoApiException;
import jakarta.servlet.http.HttpServletRequest;
import java.util.List;
import org.springframework.core.io.InputStreamResource;
import org.springframework.core.io.Resource;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpRange;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;

/** Same-origin delivery from a private bucket, with no object credentials in the browser. */
public final class OssVideoDelivery {
    private OssVideoDelivery() {}

    public static ResponseEntity<Resource> response(OssObjects objects, String key, long size, String hash,
                                                     String disposition, HttpServletRequest request) {
        if (!objects.enabled()) {
            throw new VideoApiException(HttpStatus.SERVICE_UNAVAILABLE, "OSS_STORAGE_UNAVAILABLE", "OSS storage is unavailable");
        }
        if (size <= 0 || objects.size(key, hash) != size) {
            throw new VideoApiException(HttpStatus.CONFLICT, "CONTENT_INTEGRITY_ERROR", "Stored video size does not match its registration");
        }
        String etag = "\"" + hash + "\"";
        var response = ResponseEntity.ok().contentType(MediaType.parseMediaType("video/mp4"))
                .eTag(etag).header(HttpHeaders.ACCEPT_RANGES, "bytes")
                .header(HttpHeaders.CONTENT_DISPOSITION, disposition).header("X-Content-Type-Options", "nosniff");
        if ("HEAD".equals(request.getMethod())) return response.contentLength(size).build();
        String ifRange = request.getHeader(HttpHeaders.IF_RANGE);
        String header = request.getHeader(HttpHeaders.RANGE);
        long count = size;
        String range = null;
        if (header != null && (ifRange == null || etag.equals(ifRange))) {
            try {
                List<HttpRange> ranges = HttpRange.parseRanges(header);
                if (ranges.size() != 1) throw new IllegalArgumentException();
                long start = ranges.getFirst().getRangeStart(size), end = ranges.getFirst().getRangeEnd(size);
                if (start < 0 || start >= size || end < start || end >= size) throw new IllegalArgumentException();
                range = "bytes=" + start + "-" + end;
                count = end - start + 1;
                response = ResponseEntity.status(HttpStatus.PARTIAL_CONTENT).headers(response.build().getHeaders())
                        .header(HttpHeaders.CONTENT_RANGE, "bytes " + start + "-" + end + "/" + size);
            } catch (IllegalArgumentException invalid) {
                throw new VideoApiException(HttpStatus.REQUESTED_RANGE_NOT_SATISFIABLE, "RANGE_NOT_SATISFIABLE",
                        "Request one byte range inside the video", size);
            }
        }
        String requestedRange = range;
        // Open lazily so an MVC 304 or a skipped body does not leak an OSS connection.
        return response.contentLength(count).body(new InputStreamResource(() -> objects.open(key, requestedRange, hash, size)));
    }
}
