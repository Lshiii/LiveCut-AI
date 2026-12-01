"""Worker contract for normalized user-uploaded subtitles. Parsing happens on the server."""

import re

UPLOADED_SRT_PROTOCOL = 12
SILENT_SRT_PROTOCOL = 13
UPLOADED_SRT_SOURCE = "uploaded_srt_v1"
UPLOADED_SRT_MODEL = "uploaded-srt-v1"
UPLOADED_SRT_CUES = "imported_subtitle_cues"
MAX_SRT_CUES = 10_000
MAX_SRT_CUE_UNITS = 2_000
MAX_SRT_TEXT_BYTES = 1024 * 1024
_CONTROLS = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ufeff]")


def srt_claim_matches(config: dict, stage: str, protocol: int) -> bool:
    """Private cue rows occur only in a direct imported-transcript ASR lease."""
    has_cues = UPLOADED_SRT_CUES in config
    if has_cues != (protocol == UPLOADED_SRT_PROTOCOL):
        return False
    if "transcript_source" not in config and "subtitle_sha256" not in config:
        return not has_cues and protocol != SILENT_SRT_PROTOCOL
    digest = config.get("subtitle_sha256")
    if (config.get("transcript_source") != UPLOADED_SRT_SOURCE or config.get("asr_model") != UPLOADED_SRT_MODEL
            or type(config.get("max_asr_submissions")) is not int or config["max_asr_submissions"] != 0
            or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)):
        return False
    if has_cues != (stage == "ASR" and "preparation_reuse" not in config):
        return False
    if protocol == SILENT_SRT_PROTOCOL:
        return stage in {"MEDIA", "ASR"} and config.keys().isdisjoint({"agent_turn", "clip_request"})
    if not has_cues:
        return True
    cues = config[UPLOADED_SRT_CUES]
    return isinstance(cues, list) and 1 <= len(cues) <= MAX_SRT_CUES and not {"agent_turn", "clip_request"} & config.keys()


def validate_srt_rows(rows: list[dict], duration_ms: int) -> list[dict]:
    """Check the normalized wire alongside verified media. Keep every source time and byte of text."""
    from .segmentation import SegmentationError, _inputs

    try:
        if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_SRT_CUES:
            raise ValueError
        checked = _inputs(rows, duration_ms)
        size = 0
        for index, row in enumerate(checked, 1):
            text = row["text"]
            if (row["source_chunk_id"] != "uploaded_srt" or row["utterance_id"] != f"srt_u{index:06d}"
                    or len(text) > MAX_SRT_CUE_UNITS or _CONTROLS.search(text)
                    or len(text.encode("utf-16-le")) // 2 > MAX_SRT_CUE_UNITS):
                raise ValueError
            size += len(text.encode("utf-8"))
            if size > MAX_SRT_TEXT_BYTES:
                raise ValueError
    except ValueError:
        raise SegmentationError("INVALID_SRT_TRANSCRIPT", "Uploaded subtitle cues do not fit the verified video timeline") from None
    return checked
