"""The local provider profile for visual checks on rough cuts."""

import os
import re

VISUAL_ROUGH_CUT_STAGE = "VISUAL_ROUGH_CUT"
VISUAL_ROUGH_CUT_POLICY = "whole_video_visual_rough_cut_v1"
VISUAL_ROUGH_CUT_PROTOCOL = 11
VISUAL_ROUGH_CUT_GUIDANCE_PROTOCOL = 14
VISUAL_ROUGH_CUT_COMPARISON_PROTOCOL = 15
VISUAL_ROUGH_CUT_EVIDENCE_PROTOCOL = 16
VISUAL_ROUGH_CUT_LONG_CUE_PROTOCOL = 17
VISUAL_ROUGH_CUT_FOCUS_PROTOCOL = 18
VISUAL_ROUGH_CUT_SCREEN_PROTOCOL = 19
VISUAL_ROUGH_CUT_PROTOCOLS = frozenset({
    VISUAL_ROUGH_CUT_PROTOCOL, VISUAL_ROUGH_CUT_GUIDANCE_PROTOCOL, VISUAL_ROUGH_CUT_COMPARISON_PROTOCOL,
    VISUAL_ROUGH_CUT_EVIDENCE_PROTOCOL, VISUAL_ROUGH_CUT_LONG_CUE_PROTOCOL, VISUAL_ROUGH_CUT_FOCUS_PROTOCOL,
    VISUAL_ROUGH_CUT_SCREEN_PROTOCOL,
})


def configured_clip_vision() -> tuple[str, str, str] | None:
    from .agent_visual import endpoint
    from .segmentation import SegmentationError

    model = os.environ.get("LIVECUT_AGENT_VISUAL_MODEL", "")
    base = os.environ.get("LIVECUT_AGENT_VISUAL_BASE_URL", "")
    key = os.environ.get("LIVECUT_AGENT_VISUAL_API_KEY", "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", model) or not key.strip() or "\r" in key or "\n" in key:
        return None
    try:
        return model, endpoint(base), key
    except (SegmentationError, ValueError):
        return None
