package io.livecut.sourceimports;

import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.regex.Pattern;

record SourceImportSubtitle(String format, String language, String sha256, int sizeBytes) {
    static final String HEADER = "X-LiveCut-Source-Subtitle";
    private static final int MAX_BYTES = 1024 * 1024;
    private static final Pattern DESCRIPTOR = Pattern.compile("(srt|vtt);([a-z0-9]+(?:-[a-z0-9]+)*);([0-9a-f]{64});([1-9][0-9]{0,6})");
    private static final String SHORT_CLOCK = "[0-5][0-9]:[0-5][0-9]";
    private static final String SRT_CLOCK = "[0-9]{2,4}:" + SHORT_CLOCK + "[,\\.][0-9]{3}";
    private static final String VTT_CLOCK = "(?:[0-9]{2,4}:)?" + SHORT_CLOCK + "\\.[0-9]{3}";
    private static final Pattern SRT_TIMING = Pattern.compile("(" + SRT_CLOCK + ") *--> *(" + SRT_CLOCK + ")");
    private static final Pattern VTT_TIMING = Pattern.compile("(" + VTT_CLOCK + ")[ \\t]+-->[ \\t]+(" + VTT_CLOCK + ")(?:[ \\t]+.*)?");

    static SourceImportSubtitle parse(String header) {
        if (header == null || header.length() > 112) return null;
        var fields = DESCRIPTOR.matcher(header);
        if (!fields.matches()) return null;
        String language = fields.group(2);
        int size = Integer.parseInt(fields.group(4));
        if (language.length() < 2 || language.length() > 35 || size > MAX_BYTES) return null;
        return new SourceImportSubtitle(fields.group(1), language, fields.group(3), size);
    }

    boolean verifies(byte[] content) {
        if (content.length != sizeBytes || !sha256(content).equals(sha256)) return false;
        try {
            String text = StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(content)).toString();
            return hasTimedCue(text.startsWith("\uFEFF") ? text.substring(1) : text);
        } catch (CharacterCodingException invalid) {
            return false;
        }
    }

    private boolean hasTimedCue(String text) {
        boolean vtt = format.equals("vtt");
        if (text.chars().anyMatch(code -> code == 0xfeff || (Character.isISOControl(code)
                && code != '\n' && code != '\r' && (!vtt || code != '\t')))) return false;
        if (!vtt && hasBareCarriageReturn(text)) return false;
        String[] lines = text.split("\\r\\n|\\n|\\r", -1);
        if (vtt && (!lines[0].matches("WEBVTT(?:[ \\t].*)?") || lines[0].contains("-->"))) return false;
        Pattern timing = vtt ? VTT_TIMING : SRT_TIMING;
        boolean found = false;
        for (int i = 0; i < lines.length; i++) {
            String line = lines[i].strip();
            if (vtt && line.startsWith("X-TIMESTAMP-MAP")) return false;
            if (!line.contains("-->")) continue;
            var cue = timing.matcher(line);
            if (!cue.matches() || milliseconds(cue.group(1)) >= milliseconds(cue.group(2))
                    || i + 1 == lines.length || lines[i + 1].isBlank()) return false;
            found = true;
        }
        return found;
    }

    private static boolean hasBareCarriageReturn(String text) {
        for (int i = text.indexOf('\r'); i >= 0; i = text.indexOf('\r', i + 1)) {
            if (i + 1 == text.length() || text.charAt(i + 1) != '\n') return true;
        }
        return false;
    }

    private static long milliseconds(String clock) {
        String[] units = clock.split("[:,.]");
        long seconds = 0;
        for (int i = 0; i < units.length - 1; i++) seconds = seconds * 60 + Integer.parseInt(units[i]);
        return seconds * 1000 + Integer.parseInt(units[units.length - 1]);
    }

    static String fingerprint(String header) {
        return header == null ? null : sha256(header.getBytes(StandardCharsets.UTF_8));
    }

    private static String sha256(byte[] content) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(content));
        } catch (NoSuchAlgorithmException failure) {
            throw new IllegalStateException(failure);
        }
    }
}
