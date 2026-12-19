"""Professional-broadcast observer labels ("who was the official OB watching?").

Pipeline (one match manifest → one label set):

    fetch     VOD segment (Twitch / YouTube / local file)
    extract   per-frame HUD crops at fixed fps (one ffmpeg pass)
    ocr       observed-player name bar + round timer → text (tesseract, deduped)
    calibrate vod_seconds ↔ demo_tick, per round, from the on-screen round timer
    label     per-sample POV + smoothed segments, joined with demo alive state
    qa        coverage, unmatched rate, POV-on-dead-player rate, golden agreement

Offline evaluation / learning data only. Nothing here feeds the causal
real-time director chain.
"""

from agentob.pro_ob.manifest import Manifest, load_manifest  # noqa: F401
