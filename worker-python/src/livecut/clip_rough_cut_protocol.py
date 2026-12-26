"""Worker protocols for transcript-only whole-video rough cuts."""

ROUGH_CUT_PROTOCOL = 10
ROUGH_CUT_CONTEXT_PROTOCOL = 20
ROUGH_CUT_BRIDGE_PROTOCOL = 21
ROUGH_CUT_DURATION_PROTOCOL = 22
ROUGH_CUT_SHARED_PROTOCOL = 23
ROUGH_CUT_OPTIONS_PROTOCOL = 24
ROUGH_CUT_REPAIR_PROTOCOL = 25
ROUGH_CUT_OPENING_PROTOCOL = 26
ROUGH_CUT_EXCLUSIONS_PROTOCOL = 27
ROUGH_CUT_DURATION_PHRASES_PROTOCOL = 28
ROUGH_CUT_CONTIGUOUS_PROTOCOL = 29
ROUGH_CUT_SOURCE_TRIM_PROTOCOL = 30
ROUGH_CUT_COVERAGE_PROTOCOL = 34
INDEXED_ROUGH_CUT_PROTOCOL = 37
TRANSCRIPT_INDEX_PROTOCOL = 38
EDITORIAL_ROUGH_CUT_PROTOCOL = 39
DEMONSTRATION_ROUGH_CUT_PROTOCOL = 40

# Each transcript protocol adds one capability and one planning option.
# Use the chain order rather than numeric ranges: 31 to 33 belong to ASR.
ROUGH_CUT_UPGRADES = (
    (ROUGH_CUT_CONTEXT_PROTOCOL, "context", "stitch_chapter_context"),
    (ROUGH_CUT_BRIDGE_PROTOCOL, "bridge", "extend_chapter_context"),
    (ROUGH_CUT_DURATION_PROTOCOL, "duration", "plan_duration_together"),
    (ROUGH_CUT_SHARED_PROTOCOL, "shared", "offer_shared_duration_ranges"),
    (ROUGH_CUT_OPTIONS_PROTOCOL, "options", "select_duration_option"),
    (ROUGH_CUT_REPAIR_PROTOCOL, "repair", "focus_duration_repair"),
    (ROUGH_CUT_OPENING_PROTOCOL, "opening", "offer_opening_context"),
    (ROUGH_CUT_EXCLUSIONS_PROTOCOL, "exclusions", "preserve_duration_exclusions"),
    (ROUGH_CUT_DURATION_PHRASES_PROTOCOL, "duration-phrases", "parse_compound_duration"),
    (ROUGH_CUT_CONTIGUOUS_PROTOCOL, "contiguous", "join_touching_parts"),
    (ROUGH_CUT_SOURCE_TRIM_PROTOCOL, "source-trim", "trim_duration_source"),
    (ROUGH_CUT_COVERAGE_PROTOCOL, "coverage", "preserve_rough_cut_coverage"),
    (INDEXED_ROUGH_CUT_PROTOCOL, "indexed", "indexed_rough_cut"),
    (EDITORIAL_ROUGH_CUT_PROTOCOL, "editorial", "editorial_rough_cut"),
    (DEMONSTRATION_ROUGH_CUT_PROTOCOL, "demonstration", "pair_demonstration"),
)
ROUGH_CUT_CHAPTER_PROTOCOLS = frozenset(version for version, _, _ in ROUGH_CUT_UPGRADES)
ROUGH_CUT_PROTOCOLS = frozenset({ROUGH_CUT_PROTOCOL, *ROUGH_CUT_CHAPTER_PROTOCOLS})
MAX_WORKER_PROTOCOL = DEMONSTRATION_ROUGH_CUT_PROTOCOL


def valid_rough_cut_chain(versions: tuple[int, ...]) -> bool:
    if TRANSCRIPT_INDEX_PROTOCOL in versions and INDEXED_ROUGH_CUT_PROTOCOL not in versions:
        return False
    previous = ROUGH_CUT_PROTOCOL
    for version, _, _ in ROUGH_CUT_UPGRADES:
        if version in versions and previous not in versions:
            return False
        previous = version
    return True


def rough_cut_options(protocol: int) -> dict[str, bool]:
    """Replay only the options available to the original frozen lease."""
    if protocol == ROUGH_CUT_PROTOCOL:
        return {}
    options = {}
    for version, _, option in ROUGH_CUT_UPGRADES:
        options[option] = True
        if version == protocol:
            return options
    raise ValueError("Unknown transcript rough-cut protocol")
