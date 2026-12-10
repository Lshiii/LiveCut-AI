package io.livecut.jobs;

final class ChunkedAsr {
    static final int PROTOCOL = 31;
    static final String CONFIG_KEY = "asr_strategy";
    static final String STRATEGY = "fixed_15min_v1";
    static final int MAX_SUBMISSIONS = 10;
    static final String OPERATION_PREFIX = "asr-chunk-";

    private ChunkedAsr() {}
}
