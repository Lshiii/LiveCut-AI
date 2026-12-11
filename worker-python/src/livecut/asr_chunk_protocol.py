CHUNKED_ASR_PROTOCOL = 31
CHUNKED_ASR_STRATEGY = "fixed_15min_v1"
ASR_CHUNK_MS = 15 * 60 * 1000
ASR_CHUNK_CAP = 10


def chunked_asr_claim_matches(config: dict, stage: str, protocol: int) -> bool:
    if config.get("asr_strategy") == "local_whisper_v1":
        return protocol != CHUNKED_ASR_PROTOCOL
    if "asr_strategy" not in config:
        return protocol != CHUNKED_ASR_PROTOCOL
    return (config["asr_strategy"] == CHUNKED_ASR_STRATEGY and config.get("analysis_mode") == "topics"
            and type(config.get("max_asr_submissions")) is int and config["max_asr_submissions"] == ASR_CHUNK_CAP
            and config.keys().isdisjoint({"transcript_source", "subtitle_sha256", "preparation_reuse", "agent_turn", "clip_request"})
            and (protocol == CHUNKED_ASR_PROTOCOL if stage == "ASR" else
                 stage in {"MEDIA", "SEGMENT", "TIMELINE"} and protocol == 1))
