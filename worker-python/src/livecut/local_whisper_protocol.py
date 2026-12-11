LOCAL_WHISPER_PROTOCOL = 32
LOCAL_WHISPER_CHECKPOINT_PROTOCOL = 33
LOCAL_WHISPER_PROTOCOLS = frozenset({LOCAL_WHISPER_PROTOCOL, LOCAL_WHISPER_CHECKPOINT_PROTOCOL})
LOCAL_WHISPER_STRATEGY = "local_whisper_v1"
LOCAL_WHISPER_MODEL = "whisper.cpp"


def local_whisper_claim_matches(config: dict, stage: str, protocol: int) -> bool:
    if config.get("asr_strategy") != LOCAL_WHISPER_STRATEGY:
        return protocol not in LOCAL_WHISPER_PROTOCOLS
    return (stage == "ASR" and protocol in LOCAL_WHISPER_PROTOCOLS and config.get("analysis_mode") == "topics"
            and config.get("asr_model") == LOCAL_WHISPER_MODEL
            and type(config.get("max_asr_submissions")) is int and config["max_asr_submissions"] == 0
            and config.keys().isdisjoint({"transcript_source", "subtitle_sha256", "imported_subtitle_cues",
                                          "preparation_reuse", "agent_turn", "clip_request"}))
