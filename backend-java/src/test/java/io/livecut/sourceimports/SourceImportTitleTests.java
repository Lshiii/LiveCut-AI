package io.livecut.sourceimports;

import java.nio.charset.StandardCharsets;
import java.util.Base64;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.assertEquals;

class SourceImportTitleTests {
    private static final String FALLBACK = "link-import-fallback.mp4";
    private static final String HASH = "a".repeat(64);

    @Test void malformedAbsentOversizedAndUnusableTitlesFallBack() {
        for (String invalid : new String[] {null, "", "%broken", "_w", "a".repeat(641),
            encoded(".../\\\u202e"), encoded("COM1.mp4")}) {
            assertEquals(FALLBACK, SourceImportTitle.filename(invalid, FALLBACK, HASH));
        }
    }

    @Test void boundsDisplayCodepointsAndStripsDuplicateMediaExtension() {
        assertEquals("日".repeat(120) + ".mp4",
            SourceImportTitle.filename(encoded("日".repeat(130)), FALLBACK, HASH));
        assertEquals("回看.mp4",
            SourceImportTitle.filename(encoded(" 回看.MP4.mp4 "), FALLBACK, HASH));
    }

    private static String encoded(String value) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(value.getBytes(StandardCharsets.UTF_8));
    }
}
