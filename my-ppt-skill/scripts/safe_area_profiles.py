"""Shared safe-area measurements used by QA, layout lint, and copyfit."""

SAFE_AREA_PROFILES: dict[str, dict[str, float]] = {
    "legacy": {"pad_x": 28.0, "pad_top": 28.0, "pad_bottom": 40.0},
    "presentation": {"pad_x": 24.0, "pad_top": 24.0, "pad_bottom": 20.0},
}
DEFAULT_SAFE_AREA_PROFILE = "presentation"


def safe_area_for_profile(name: str, *, fallback: str = DEFAULT_SAFE_AREA_PROFILE) -> dict[str, float]:
    return SAFE_AREA_PROFILES.get(name, SAFE_AREA_PROFILES[fallback])
