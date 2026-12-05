package io.livecut.video;

import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.UUID;

import io.livecut.storage.OssObjects;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.http.HttpStatus;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

class OssOriginalVideoMvcTests {
    @TempDir Path root;

    @Test
    void existingLocalSourceHasPrecedenceAndMissingRemoteSourceKeepsPublic404() throws Exception {
        OssObjects oss = mock(OssObjects.class);
        VideoService service = mock(VideoService.class);
        var storage = new VideoStorage(root, 1024, oss);
        String id = UUID.randomUUID().toString(), key = "videos/" + id + ".mp4", hash = "a".repeat(64);
        byte[] bytes = VideoStorageTests.mp4Header();
        Path source = Files.write(storage.resolve(key), bytes);
        when(service.get(id)).thenReturn(new VideoAsset(id, "test.mp4", hash, key, bytes.length,
                "HEADER_CHECKED", Instant.EPOCH));
        var mvc = MockMvcBuilders.standaloneSetup(new VideoController(service, storage, oss))
                .setControllerAdvice(new ApiErrorHandler()).build();
        String url = "/api/videos/" + id + "/content";
        mvc.perform(get(url)).andExpect(status().isOk()).andExpect(content().bytes(bytes));
        verifyNoInteractions(oss);

        Files.delete(source);
        when(oss.enabled()).thenReturn(true);
        when(oss.size(key, hash)).thenThrow(new VideoApiException(HttpStatus.NOT_FOUND,
                "OSS_OBJECT_NOT_FOUND", "Object unavailable"));
        mvc.perform(get(url).accept("video/mp4")).andExpect(status().isNotFound())
                .andExpect(jsonPath("$.error_code").value("VIDEO_CONTENT_NOT_FOUND"));
    }
}
