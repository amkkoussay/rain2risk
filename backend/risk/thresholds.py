"""Heuristic thresholds, loaded from params.json via project_config.

The score is a heuristic screening index — not a calibrated flood model
and not a probability. (The trained model is a separate, labelled path:
backend/ml/, docs/model-card.md.) Edit params.json to change
weights or breakpoints; validation there rejects weights that do not sum
to 1 instead of silently rescaling every score.
"""

from project_config import PARAMS

WEIGHTS = dict(PARAMS["heuristic_weights"])
RISK_LEVELS = tuple((limit, name) for limit, name in PARAMS["risk_levels"])
RAINFALL_POINTS = tuple(
    (float(mm), float(score)) for mm, score in PARAMS["rainfall_points_mm_to_score"]
)
MAX_SLOPE_DEG = float(PARAMS["max_slope_deg"])
MAX_WATER_DISTANCE_M = float(PARAMS["max_water_distance_m"])
