package io.livecut.jobs;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import io.livecut.captions.CaptionMapper;
import org.springframework.http.HttpStatus;

record UploadedSubtitles(String sha256, List<Map<String, Object>> cues) {
    static final int PROTOCOL = 12;
    static final int SILENT_MEDIA_PROTOCOL = 13;
    static final String SOURCE = "uploaded_srt_v1";
    static final String MODEL = "uploaded-srt-v1";
    static final int MAX_BYTES = 1024 * 1024;
    private static final String CLOCK = "([0-9]{2,4}):([0-5][0-9]):([0-5][0-9])[,\\.]([0-9]{3})";
    private static final Pattern TIMING = Pattern.compile(CLOCK + " *--> *" + CLOCK);

    static UploadedSubtitles parse(String raw) {
        if (raw.length() > MAX_BYTES) throw invalid("Subtitle file exceeds 1 MiB");
        validateUnicode(raw);
        byte[] bytes = raw.getBytes(StandardCharsets.UTF_8);
        if (bytes.length > MAX_BYTES) throw invalid("Subtitle file exceeds 1 MiB");
        String normalized = (raw.startsWith("\uFEFF") ? raw.substring(1) : raw).replace("\r\n", "\n");
        String[] lines = normalized.split("\n", -1);
        List<Map<String, Object>> cues = new ArrayList<>();
        long previousEnd = 0;
        int index = 0;
        while (index < lines.length) {
            if (lines[index].isBlank()) {
                index++;
                continue;
            }
            if (cues.size() == CaptionMapper.MAX_CUES) throw invalid("Subtitle file exceeds 10,000 cues");
            String timestamp = lines[index++].strip();
            if (timestamp.matches("[0-9]+") && index < lines.length) timestamp = lines[index++].strip();
            Matcher timing = TIMING.matcher(timestamp);
            if (!timing.matches()) throw invalid("Cue " + (cues.size() + 1) + " has an invalid SRT timestamp");
            long start = milliseconds(timing, 1);
            long end = milliseconds(timing, 5);
            if (start < previousEnd || end <= start) {
                throw invalid("Cue " + (cues.size() + 1) + " is overlapping, out of order or empty");
            }
            int textStart = index;
            while (index < lines.length && !lines[index].isBlank()) index++;
            StringBuilder text = new StringBuilder();
            for (int line = textStart; line < index; line++) {
                if (TIMING.matcher(lines[line].strip()).matches()) {
                    throw invalid("Cue " + (cues.size() + 1) + " is missing a blank separator");
                }
                if (line > textStart) text.append('\n');
                text.append(lines[line]);
                if (text.length() > CaptionMapper.MAX_TEXT_CHARACTERS_PER_CUE) {
                    throw invalid("Cue " + (cues.size() + 1) + " exceeds 2,000 text characters");
                }
            }
            String content = text.toString().strip();
            if (content.codePoints().allMatch(value -> Character.isWhitespace(value) || Character.isSpaceChar(value))) {
                throw invalid("Cue " + (cues.size() + 1) + " has no text");
            }
            cues.add(Map.of("utterance_id", String.format(Locale.ROOT, "srt_u%06d", cues.size() + 1),
                    "start_ms", start, "end_ms", end, "text", content, "source_chunk_id", "uploaded_srt"));
            previousEnd = end;
        }
        if (cues.isEmpty()) throw invalid("Subtitle file has no cues");
        try {
            String hash = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
            return new UploadedSubtitles(hash, List.copyOf(cues));
        } catch (NoSuchAlgorithmException unavailable) {
            throw new IllegalStateException(unavailable);
        }
    }

    private static void validateUnicode(String raw) {
        for (int index = 0; index < raw.length(); index++) {
            char character = raw.charAt(index);
            if (Character.isHighSurrogate(character)) {
                if (++index == raw.length() || !Character.isLowSurrogate(raw.charAt(index))) {
                    throw invalid("Subtitle file contains malformed Unicode");
                }
            } else if (Character.isLowSurrogate(character)
                    || (Character.isISOControl(character) && character != '\n'
                    && (character != '\r' || index + 1 == raw.length() || raw.charAt(index + 1) != '\n'))
                    || (character == '\uFEFF' && index != 0)) {
                throw invalid("Subtitle file contains an unsupported character");
            }
        }
    }

    private static long milliseconds(Matcher timing, int first) {
        return Long.parseLong(timing.group(first)) * 3_600_000
                + Long.parseLong(timing.group(first + 1)) * 60_000
                + Long.parseLong(timing.group(first + 2)) * 1_000
                + Long.parseLong(timing.group(first + 3));
    }

    private static JobException invalid(String message) {
        return new JobException(HttpStatus.BAD_REQUEST, "INVALID_SUBTITLE_SRT", message);
    }
}
