"""Map identifiers supported by the generic live state builder and planner."""
STREAM_MAPS = ("de_mirage", "de_dust2", "de_inferno", "de_nuke")
DEFAULT_MAP = "de_mirage"


def check_map(value):
    if value not in STREAM_MAPS:
        raise ValueError("unsupported stream map")
    return value
