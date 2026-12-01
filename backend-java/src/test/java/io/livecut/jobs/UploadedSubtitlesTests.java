package io.livecut.jobs;

import java.util.List;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class UploadedSubtitlesTests {
    private static final String FIRST = "00:00:00,000 --> 00:00:01,000\n";

    @Test
    void rejectsMalformedOverlappingAndEmptyCues() {
        for (String invalid : List.of("", "1\nnot a time\nText", FIRST + " ",
                FIRST + "A\n\n7\n00:00:00,900 --> 00:00:01,500\nB",
                FIRST + "A\n7\n00:00:01,000 --> 00:00:01,500\nB",
                "00:00:01,000 --> 00:00:01,000\nA",
                "00:60:00,000 --> 00:60:01,000\nA",
                FIRST + "A\rB", FIRST + "A\u0000B", FIRST + "A\u0085B", FIRST + "A\uFEFFB",
                FIRST + Character.toString(0xD800))) {
            assertEquals("INVALID_SUBTITLE_SRT", assertThrows(JobException.class, () -> UploadedSubtitles.parse(invalid)).getCode());
        }
    }

    @Test
    void enforcesUtf8AndIndividualCueSize() {
        assertThrows(JobException.class, () -> UploadedSubtitles.parse(FIRST + "😀".repeat(1001)));
        assertEquals(1000, ((String) UploadedSubtitles.parse(FIRST + "中".repeat(1000)).cues().getFirst().get("text")).length());
        assertThrows(JobException.class, () -> UploadedSubtitles.parse("中".repeat(UploadedSubtitles.MAX_BYTES / 3 + 1)));
    }
}
