package io.livecut.sourceimports;

import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.Locale;
import java.util.regex.Pattern;
import io.livecut.video.SourceMediaFilename;

/** Optional display text from the authenticated downloader, independently checked at publication. */
final class SourceImportTitle {
    static final String HEADER = "X-LiveCut-Source-Title";
    private static final int MAX_CODEPOINTS = 120;
    private static final Pattern ENCODED = Pattern.compile("[A-Za-z0-9_-]{1,640}");
    private static final Pattern UNSAFE = Pattern.compile("[\\\\/<>:\"|?*%\\p{C}\\p{Z}\\s]+");
    private static final Pattern EDGE = Pattern.compile("^[ .]+|[ .]+$");

    private SourceImportTitle() {}

    static String filename(String encoded, String fallback, String hash) {
        if (encoded == null || !ENCODED.matcher(encoded).matches()) return fallback;
        String decoded;
        try {
            decoded = StandardCharsets.UTF_8.newDecoder()
                .decode(ByteBuffer.wrap(Base64.getUrlDecoder().decode(encoded))).toString();
        } catch (IllegalArgumentException | CharacterCodingException invalid) {
            return fallback;
        }
        String cleaned = UNSAFE.matcher(decoded).replaceAll(" ");
        int length = Math.min(cleaned.codePointCount(0, cleaned.length()), MAX_CODEPOINTS);
        String title = EDGE.matcher(cleaned.substring(0, cleaned.offsetByCodePoints(0, length))).replaceAll("");
        while (title.toLowerCase(Locale.ROOT).endsWith(".mp4")) {
            title = EDGE.matcher(title.substring(0, title.length() - 4)).replaceAll("");
        }
        if (title.isEmpty()) return fallback;
        String displayed = title + ".mp4";
        return displayed.equals(SourceMediaFilename.portable(displayed, hash)) ? displayed : fallback;
    }
}
