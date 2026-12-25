"""Single source of truth for run parameters (params.json).

The headline score is a heuristic screening index, not a calibrated flood
model. The separate trained-model path (backend/ml, synthetic data only --
see docs/model-card.md) takes its level thresholds from the same file.
Parameters live in params.json at the repo root so a
run's settings are visible in files, not buried in code edits. Built-in
defaults mirror params.json and are used only if the file is missing (for
example in a partial deployment); a malformed file fails loudly instead of
silently changing scores.
"""

import json
from pathlib import Path

PARAMS_PATH = Path(__file__).resolve().parent.parent / "params.json"

_DEFAULTS = {
    "heuristic_weights": {
        "rainfall": 0.40, "slope": 0.20, "elevation": 0.15,
        "built_up": 0.15, "water_distance": 0.10,
    },
    "risk_levels": [[25, "LOW"], [50, "MODERATE"], [75, "HIGH"], [101, "VERY_HIGH"]],
    "rainfall_points_mm_to_score": [[0, 0], [10, 15], [25, 35], [50, 65], [75, 85], [100, 100]],
    "max_slope_deg": 10.0,
    "max_water_distance_m": 2000.0,
    "timeouts_seconds": {
        "openweather": 10, "open_meteo_elevation": 30, "overpass_osm": 90,
        "worldcover_metadata": 30, "worldcover_tile": 60,
    },
    "cache": {
        "weather_ttl_seconds": 300, "weather_max_entries": 256,
        "gis_disk_ttl_seconds": 604800,
    },
    "ml_model": {
        "enabled": True,
        "level_thresholds": [[0.25, "LOW"], [0.5, "MODERATE"],
                             [0.75, "HIGH"], [1.01, "VERY_HIGH"]],
    },
}


def _validate(params: dict) -> dict:
    weights = params["heuristic_weights"]
    if abs(sum(weights.values()) - 1.0) > 1e-9:
        raise ValueError("heuristic_weights in params.json must sum to 1")
    if any(w < 0 for w in weights.values()):
        raise ValueError("heuristic_weights must be non-negative")
    points = params["rainfall_points_mm_to_score"]
    if [p[0] for p in points] != sorted(p[0] for p in points):
        raise ValueError("rainfall_points_mm_to_score must be sorted by mm")
    for section in ("timeouts_seconds", "cache"):
        if any(v <= 0 for v in params[section].values()):
            raise ValueError(f"{section} values must be positive")
    thresholds = params.get("ml_model", {}).get("level_thresholds", [])
    limits = [float(t[0]) for t in thresholds]
    if limits != sorted(limits) or (limits and limits[-1] <= 1.0):
        raise ValueError("ml_model.level_thresholds must ascend past 1.0")
    return params


def load_params(path: Path = PARAMS_PATH) -> dict:
    if not path.exists():
        return _validate(json.loads(json.dumps(_DEFAULTS)))
    return _validate(json.loads(path.read_text(encoding="utf-8")))


PARAMS = load_params()
