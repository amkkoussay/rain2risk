"""Feature engineering for the trained model.

Raw inputs are exactly the five quantities the heuristic already consumes
(rainfall, slope, elevation, built-up share, distance to water), so the
model path needs no new provider and the two producers stay comparable.

Missing data: production layers really do go missing (ESA WorldCover
built-up is currently unavailable), so instead of refusing to predict or
silently treating missing as zero, each raw input gets a missingness
indicator feature and its value is imputed with the *training-set median*
stored in the artefact. The API reports which inputs were missing, so a
prediction made on partial data is labelled as such. If every input is
missing the model path reports unavailable rather than guessing.
"""

import math
from typing import Any

RAW_INPUTS = ("rain_6h_mm", "slope_deg", "rel_elevation", "built_up", "water_distance_m")

FEATURE_NAMES = (
    "log1p_rain",
    "rain_scaled",
    "flatness",
    "slope_scaled",
    "low_lying",
    "log_elevation",
    "built_up",
    "water_proximity",
    "rain_x_built_up",
    "rain_x_flatness",
    "rain_x_water_proximity",
    "built_up_x_flatness",
    "rain_missing",
    "slope_missing",
    "elevation_missing",
    "built_up_missing",
    "water_missing",
)


def _finite(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def raw_inputs_from_cell(weather: dict[str, Any], geo: dict[str, Any]) -> dict[str, float | None]:
    """Extract the five raw model inputs from the same dicts the heuristic gets.

    ``geo`` carries elevation_m plus the grid min/max; relative elevation
    (0 = lowest cell in the grid, 1 = highest) is derived here so training
    and serving compute it identically.
    """
    rainfall = weather.get("rainfall", weather) or {}
    rain = None
    for key in ("next_6h_mm", "rain_6h", "next_3h_mm", "rain_3h", "next_1h_mm", "rain_1h"):
        if rainfall.get(key) is not None:
            rain = _finite(rainfall[key])
            break

    elevation = _finite(geo.get("elevation_m"))
    low = _finite(geo.get("min_elevation_m"))
    high = _finite(geo.get("max_elevation_m"))
    rel_elevation = None
    if elevation is not None and low is not None and high is not None and high > low:
        rel_elevation = min(1.0, max(0.0, (elevation - low) / (high - low)))

    return {
        "rain_6h_mm": rain,
        "slope_deg": _finite(geo.get("slope_deg")),
        "rel_elevation": rel_elevation,
        "elevation_m": elevation,
        "built_up": _finite(geo.get("built_up")),
        "water_distance_m": _finite(geo.get("water_distance_m")),
    }


def build_features(raw: dict[str, float | None], medians: dict[str, float]) -> list[float]:
    """Map raw inputs to the fixed-order feature vector in FEATURE_NAMES.

    ``medians`` are training-set medians from the artefact, used only to
    impute a missing raw value; the matching *_missing indicator tells the
    model the value was imputed.
    """
    def value(name: str) -> tuple[float, float]:
        present = _finite(raw.get(name))
        if present is None:
            return float(medians[name]), 1.0
        return present, 0.0

    rain, rain_missing = value("rain_6h_mm")
    slope, slope_missing = value("slope_deg")
    rel_elevation, elevation_missing = value("rel_elevation")
    built_up, built_up_missing = value("built_up")
    water_distance, water_missing = value("water_distance_m")
    elevation_m = _finite(raw.get("elevation_m"))
    if elevation_m is None:
        elevation_m = float(medians["elevation_m"])

    rain = min(max(rain, 0.0), 250.0)
    slope = min(max(slope, 0.0), 45.0)
    rel_elevation = min(max(rel_elevation, 0.0), 1.0)
    built_up = min(max(built_up, 0.0), 1.0)
    water_distance = min(max(water_distance, 0.0), 10000.0)

    log1p_rain = math.log1p(rain)
    flatness = math.exp(-slope / 4.0)
    water_proximity = math.exp(-water_distance / 600.0)

    return [
        log1p_rain,
        rain / 100.0,
        flatness,
        slope / 15.0,
        1.0 - rel_elevation,
        math.log1p(max(elevation_m, 0.0)) / 8.0,
        built_up,
        water_proximity,
        log1p_rain * built_up,
        log1p_rain * flatness,
        log1p_rain * water_proximity,
        built_up * flatness,
        rain_missing,
        slope_missing,
        elevation_missing,
        built_up_missing,
        water_missing,
    ]


def missing_inputs(raw: dict[str, float | None]) -> list[str]:
    return [name for name in RAW_INPUTS if _finite(raw.get(name)) is None]
