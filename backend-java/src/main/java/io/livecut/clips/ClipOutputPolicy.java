package io.livecut.clips;

import io.livecut.jobs.TranscriptIndex;
import java.util.regex.Pattern;

/** New ordinary requests can explicitly ask for several subjects in one exported clip. */
final class ClipOutputPolicy {
    static final String SINGLE_MONTAGE = "single_montage_v1";
    static final String MONTAGE_PROMPT = "montage-clips-v1";
    static final int MONTAGE_PROTOCOL = 7;
    static final String WHOLE_VIDEO = "whole_video_rough_cut_v1";
    static final String ROUGH_CUT_PROMPT = "rough-cut-clips-v1";
    static final String ROUGH_CUT_DURATION_PHRASES_PROMPT = "rough-cut-clips-v2";
    static final String ROUGH_CUT_CONTIGUOUS_PROMPT = "rough-cut-clips-v3";
    static final String ROUGH_CUT_SOURCE_TRIM_PROMPT = "rough-cut-clips-v4";
    static final String ROUGH_CUT_COVERAGE_PROMPT = "rough-cut-clips-v5";
    static final String INDEXED_ROUGH_CUT_PROMPT = "rough-cut-clips-v6";
    static final String EDITORIAL_ROUGH_CUT_PROMPT = "rough-cut-clips-v7";
    static final String DEMONSTRATION_ROUGH_CUT_PROMPT = "rough-cut-clips-v8";
    static final String STAGE_PROTOCOL = "frozen_transcript_rough_cut_protocol";
    static final int ROUGH_CUT_PROTOCOL = 10;
    static final int ROUGH_CUT_CONTEXT_PROTOCOL = 20;
    static final int ROUGH_CUT_BRIDGE_PROTOCOL = 21;
    static final int ROUGH_CUT_DURATION_PROTOCOL = 22;
    static final int ROUGH_CUT_SHARED_PROTOCOL = 23;
    static final int ROUGH_CUT_OPTIONS_PROTOCOL = 24;
    static final int ROUGH_CUT_REPAIR_PROTOCOL = 25;
    static final int ROUGH_CUT_OPENING_PROTOCOL = 26;
    static final int ROUGH_CUT_EXCLUSIONS_PROTOCOL = 27;
    static final int ROUGH_CUT_DURATION_PHRASES_PROTOCOL = 28;
    static final int ROUGH_CUT_CONTIGUOUS_PROTOCOL = 29;
    static final int ROUGH_CUT_SOURCE_TRIM_PROTOCOL = 30;
    static final int ROUGH_CUT_COVERAGE_PROTOCOL = 34;
    static final int INDEXED_ROUGH_CUT_PROTOCOL = TranscriptIndex.CUT_PROTOCOL;
    static final int EDITORIAL_ROUGH_CUT_PROTOCOL = TranscriptIndex.EDITORIAL_PROTOCOL;
    static final int DEMONSTRATION_ROUGH_CUT_PROTOCOL = TranscriptIndex.DEMONSTRATION_PROTOCOL;

    private static final Pattern JOIN = Pattern.compile(
        "(?:剪辑?|拼接?|合并)(?:到|在|成)一起|(?:合成|拼成|拼接成|合并成|剪成)(?:一条|一个)(?:视频|短片|成片)?");
    private static final Pattern SEPARATE_OUTPUTS = Pattern.compile(
        "(?:分别|各自|各|分开)(?:剪辑?|生成|输出|导出|做成)|(?:分成|拆成|导出|生成|输出)(?:为|成)?(?:两|多|[二三四五六七八九十]|[2-9])[条个](?:独立的?)?(?:视频|短片|成片)");
    private static final Pattern QUOTED = Pattern.compile("“[^”]*”|「[^」]*」|\"[^\"]*\"");
    private static final Pattern NEGATIVE = Pattern.compile(
        "不要|不用|不需要|不必|不能|不可以|不想|不可|不得|禁止|请勿|避免|无需|别把|别将|(?:不|别|勿)(?=剪|拼|合)");

    static String detect(String instruction) {
        String request = QUOTED.matcher(instruction).replaceAll(" ");
        if (SEPARATE_OUTPUTS.matcher(request).find()) return null;
        for (String clause : request.split("[，,。；;！!？?\\n]")) {
            if (JOIN.matcher(clause).find() && !NEGATIVE.matcher(clause).find()) return SINGLE_MONTAGE;
        }
        return null;
    }

    static boolean wholeVideo(Object policy) {
        return WHOLE_VIDEO.equals(policy) || ClipVisualReview.POLICY.equals(policy);
    }

    static String stageType(String policy, AnswerClipSource.Frozen answer) {
        if (ClipVisualReview.POLICY.equals(policy)) return ClipVisualReview.STAGE;
        return answer == null ? "SEGMENT" : AnswerClipSource.STAGE;
    }

    static int requiredProtocol(String policy, AnswerClipSource.Frozen answer) {
        if (ClipVisualReview.POLICY.equals(policy)) return ClipVisualReview.DURATION_PROTOCOL;
        if (WHOLE_VIDEO.equals(policy)) return ROUGH_CUT_COVERAGE_PROTOCOL;
        return SINGLE_MONTAGE.equals(policy) ? MONTAGE_PROTOCOL : AnswerClipSource.requiredProtocol(answer);
    }

    static boolean transcriptRoughCutProtocol(int protocol) {
        return protocol == ROUGH_CUT_PROTOCOL || transcriptContextProtocol(protocol);
    }

    static boolean transcriptContextProtocol(int protocol) {
        // Protocols 31–33 belong to ASR, not to transcript rough cuts.
        return protocol == ROUGH_CUT_COVERAGE_PROTOCOL || protocol == INDEXED_ROUGH_CUT_PROTOCOL
            || protocol == EDITORIAL_ROUGH_CUT_PROTOCOL || protocol == DEMONSTRATION_ROUGH_CUT_PROTOCOL
            || (protocol >= ROUGH_CUT_CONTEXT_PROTOCOL && protocol <= ROUGH_CUT_SOURCE_TRIM_PROTOCOL);
    }

    static String transcriptPrompt(Object protocol) {
        if (!(protocol instanceof Number value)) return ROUGH_CUT_PROMPT;
        return switch (value.intValue()) {
            case ROUGH_CUT_COVERAGE_PROTOCOL -> ROUGH_CUT_COVERAGE_PROMPT;
            case INDEXED_ROUGH_CUT_PROTOCOL -> INDEXED_ROUGH_CUT_PROMPT;
            case EDITORIAL_ROUGH_CUT_PROTOCOL -> EDITORIAL_ROUGH_CUT_PROMPT;
            case DEMONSTRATION_ROUGH_CUT_PROTOCOL -> DEMONSTRATION_ROUGH_CUT_PROMPT;
            case ROUGH_CUT_SOURCE_TRIM_PROTOCOL -> ROUGH_CUT_SOURCE_TRIM_PROMPT;
            case ROUGH_CUT_CONTIGUOUS_PROTOCOL -> ROUGH_CUT_CONTIGUOUS_PROMPT;
            case ROUGH_CUT_DURATION_PHRASES_PROTOCOL -> ROUGH_CUT_DURATION_PHRASES_PROMPT;
            default -> ROUGH_CUT_PROMPT;
        };
    }

    private ClipOutputPolicy() {}
}
