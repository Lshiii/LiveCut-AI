package io.livecut.storage;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import io.livecut.video.VideoApiException;
import java.io.ByteArrayInputStream;
import java.io.InputStream;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpHeaders;
import org.springframework.mock.web.MockHttpServletRequest;

class OssVideoDeliveryTests {
    private static final String KEY = "exports/sha256/a.mp4";
    private static final String HASH = "a".repeat(64);
    private final OssObjects objects = mock(OssObjects.class);

    @BeforeEach
    void configure() {
        when(objects.enabled()).thenReturn(true);
        when(objects.size(KEY, HASH)).thenReturn(8L);
    }

    @Test
    void headAndEtagWithoutBodyNeverOpenProviderStream() {
        var response = OssVideoDelivery.response(objects, KEY, 8, HASH, "inline", new MockHttpServletRequest("HEAD", "/"));
        assertEquals(200, response.getStatusCode().value());
        assertEquals(8, response.getHeaders().getContentLength());
        assertEquals("\"" + HASH + "\"", response.getHeaders().getETag());
        assertNull(response.getBody());
        verify(objects, never()).open(anyString(), nullable(String.class), anyString(), anyLong());
    }

    @Test
    void openEndedAndStaleIfRangeHaveUnambiguousLengths() throws Exception {
        var request = new MockHttpServletRequest("GET", "/");
        request.addHeader(HttpHeaders.RANGE, "bytes=5-");
        when(objects.open(KEY, "bytes=5-7", HASH, 8)).thenReturn(new ByteArrayInputStream(new byte[] {6, 7, 8}));
        var partial = OssVideoDelivery.response(objects, KEY, 8, HASH, "inline", request);
        verify(objects, never()).open(anyString(), nullable(String.class), anyString(), anyLong());
        assertEquals(206, partial.getStatusCode().value());
        assertEquals("bytes 5-7/8", partial.getHeaders().getFirst(HttpHeaders.CONTENT_RANGE));
        try (InputStream stream = partial.getBody().getInputStream()) {
            assertArrayEquals(new byte[] {6, 7, 8}, stream.readAllBytes());
        }
        request.addHeader(HttpHeaders.IF_RANGE, "\"old\"");
        var full = OssVideoDelivery.response(objects, KEY, 8, HASH, "inline", request);
        assertEquals(200, full.getStatusCode().value());
        assertEquals(8, full.getHeaders().getContentLength());
        assertNull(full.getHeaders().getFirst(HttpHeaders.CONTENT_RANGE));
    }

    @Test
    void invalidRangesAndSizeMismatchAreRejectedBeforeOpeningBody() {
        for (String range : new String[] {"bytes=8-", "bytes=-0", "bytes=0-1,4-5"}) {
            var request = new MockHttpServletRequest("GET", "/");
            request.addHeader(HttpHeaders.RANGE, range);
            var error = assertThrows(VideoApiException.class, () -> OssVideoDelivery.response(objects, KEY, 8, HASH, "inline", request));
            assertEquals(416, error.getStatus().value());
            assertEquals(8L, error.getResourceLength());
        }
        var error = assertThrows(VideoApiException.class, () -> OssVideoDelivery.response(objects, KEY, 9, HASH, "inline", new MockHttpServletRequest("GET", "/")));
        assertEquals(409, error.getStatus().value());
        verify(objects, never()).open(anyString(), nullable(String.class), anyString(), anyLong());
    }
}
