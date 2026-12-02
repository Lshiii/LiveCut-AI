package io.livecut.video;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpServletResponseWrapper;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.Arrays;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.slf4j.LoggerFactory;
import org.springframework.core.io.support.ResourceRegion;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpOutputMessage;
import org.springframework.http.MediaType;
import org.springframework.http.converter.ResourceRegionHttpMessageConverter;
import org.springframework.http.converter.json.JacksonJsonHttpMessageConverter;
import org.springframework.http.server.ServletServerHttpResponse;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.context.request.async.AsyncRequestNotUsableException;
import org.springframework.web.servlet.mvc.method.annotation.ExceptionHandlerExceptionResolver;

class VideoStreamingErrorsMvcTests {
    @TempDir Path storageRoot;
    private final String id = UUID.randomUUID().toString();
    private final byte[] bytes = VideoStorageTests.mp4Header();

    @Test
    void committedClientDisconnectKeepsThePartialVideoResponse() throws Exception {
        var failure = new AsyncRequestNotUsableException("ServletOutputStream failed to write", new IOException("broken pipe"));
        try (var logs = new LogCapture(ExceptionHandlerExceptionResolver.class)) {
            expectCommittedRange(failure);
            assertTrue(logs.list.stream().noneMatch(event -> event.getFormattedMessage().contains("Failure in @ExceptionHandler")));
        }
    }

    @Test
    void committedStorageFailureReachesTheContainerAfterBeingLogged() throws Exception {
        var failure = new IOException("private storage location");
        try (var logs = new LogCapture(ApiErrorHandler.class);
             var resolverLogs = new LogCapture(ExceptionHandlerExceptionResolver.class)) {
            MockMvc mvc = mvc(failure, true);
            var propagated = assertThrows(IOException.class,
                    () -> mvc.perform(get(contentPath()).header(HttpHeaders.RANGE, "bytes=0-3")));
            assertSame(failure, propagated);
            assertEquals(1, logs.list.size());
            String warning = logs.list.getFirst().getFormattedMessage();
            assertTrue(warning.contains("Video content write failed after HTTP 206"), warning);
            assertTrue(warning.contains("java.io.IOException"), warning);
            assertFalse(warning.contains(failure.getMessage()), warning);
            assertTrue(resolverLogs.list.stream().noneMatch(event -> event.getFormattedMessage().contains("Failure in @ExceptionHandler")));
        }
    }

    @Test
    void preCommitFailuresKeepTheirNormalJsonResponses() throws Exception {
        MockMvc mvc = mvc(new IOException("video source could not be read"), false);
        mvc.perform(get(contentPath()).accept("video/mp4").header(HttpHeaders.RANGE, "bytes=0-3"))
                .andExpect(status().isInternalServerError())
                .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_JSON))
                .andExpect(jsonPath("$.error_code").value("INTERNAL_ERROR"));
        mvc.perform(get(contentPath()).accept("video/mp4").header(HttpHeaders.RANGE, "bytes=999-1000"))
                .andExpect(status().isRequestedRangeNotSatisfiable())
                .andExpect(header().string(HttpHeaders.CONTENT_RANGE, "bytes */" + bytes.length))
                .andExpect(content().contentTypeCompatibleWith(MediaType.APPLICATION_JSON))
                .andExpect(jsonPath("$.error_code").value("RANGE_NOT_SATISFIABLE"));
    }

    private void expectCommittedRange(IOException failure) throws Exception {
        var result = mvc(failure, true).perform(get(contentPath()).header(HttpHeaders.RANGE, "bytes=0-3"))
                .andExpect(status().isPartialContent())
                .andExpect(header().string(HttpHeaders.CONTENT_RANGE, "bytes 0-3/" + bytes.length))
                .andExpect(content().contentType("video/mp4"))
                .andExpect(content().bytes(Arrays.copyOf(bytes, 4)))
                .andReturn();
        assertSame(failure, result.getResolvedException());
        assertTrue(result.getResponse().isCommitted());
    }

    private MockMvc mvc(IOException failure, boolean commit) throws IOException {
        VideoService service = mock(VideoService.class);
        VideoStorage storage = new VideoStorage(storageRoot, 1024);
        String sourceKey = "videos/" + id + ".mp4";
        Files.write(storage.resolve(sourceKey), bytes);
        when(service.get(id)).thenReturn(new VideoAsset(id, "sample.mp4", "a".repeat(64), sourceKey,
                bytes.length, "HEADER_CHECKED", Instant.EPOCH));
        var regionConverter = new ResourceRegionHttpMessageConverter() {
            @Override
            protected void writeResourceRegion(ResourceRegion region, HttpOutputMessage output) throws IOException {
                if (commit) {
                    super.writeResourceRegion(region, output);
                    ((ServletServerHttpResponse) output).getServletResponse().flushBuffer();
                }
                throw failure;
            }
        };
        return MockMvcBuilders.standaloneSetup(new VideoController(service, storage))
                .setControllerAdvice(new ApiErrorHandler())
                .setMessageConverters(regionConverter, new JacksonJsonHttpMessageConverter())
                .addFilters((request, response, chain) -> chain.doFilter(request,
                        new HttpServletResponseWrapper((HttpServletResponse) response) {
                            @Override
                            public void setHeader(String name, String value) {
                                // Tomcat ignores header changes once the response is on the wire.
                                if (!isCommitted()) super.setHeader(name, value);
                            }
                        }))
                .build();
    }

    private String contentPath() { return "/api/videos/" + id + "/content"; }

    private static final class LogCapture extends ListAppender<ILoggingEvent> implements AutoCloseable {
        private final Logger logger;

        LogCapture(Class<?> type) {
            logger = (Logger) LoggerFactory.getLogger(type);
            start();
            logger.addAppender(this);
        }

        @Override
        public void close() {
            logger.detachAppender(this);
            stop();
        }
    }
}
