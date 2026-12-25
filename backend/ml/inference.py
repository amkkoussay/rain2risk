"""Serving path for the trained model: verified artefact in, labelled
prediction out. A missing or corrupted artefact degrades to
``status: unavailable`` -- the heuristic keeps running and no ML claim is
made for a number the model did not produce.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

from .estimators import estimator_from_dict
from .features import build_features, missing_inputs, raw_inputs_from_cell
from .train import ARTEFACT_PATH, CHECKSUM_PATH

_cache: dict[str, Any] = {}


class ArtefactError(RuntimeError):
    pass


def load_artefact(artefact_path: Path = ARTEFACT_PATH,
                  checksum_path: Path = CHECKSUM_PATH) -> dict[str, Any]:
    if not artefact_path.exists() or not checksum_path.exists():
        raise ArtefactError("model artefact is not present")
    payload = artefact_path.read_bytes()
    expected = checksum_path.read_text(encoding="utf-8").split()[0]
    actual = hashlib.sha256(payload).hexdigest()
    if actual != expected:
        raise ArtefactError("model artefact checksum mismatch; refusing to serve it")
    return json.loads(payload.decode("utf-8"))


def _loaded() -> tuple[Any, dict[str, Any]]:
    if "estimator" not in _cache:
        artefact = load_artefact()
        _cache["artefact"] = artefact
        _cache["estimator"] = estimator_from_dict(artefact["estimator"])
    return _cache["estimator"], _cache["artefact"]


def predict(weather: dict[str, Any], geo: dict[str, Any],
            level_thresholds: list[list]) -> dict[str, Any]:
    """Predict for one cell, labelled with its producer and its gaps."""
    raw = raw_inputs_from_cell(weather, geo)
    missing = missing_inputs(raw)
    base = {
        "produced_by": "ml_model",
        "inputs_missing": missing,
        "dataset_kind": "synthetic",
    }
    if len(missing) == len(raw) - 1:  # every model input missing
        return {**base, "status": "unavailable", "probability": None, "level": "UNAVAILABLE",
                "reason": "all model inputs are unavailable"}
    try:
        estimator, artefact = _loaded()
    except (ArtefactError, ValueError, KeyError) as error:
        return {**base, "status": "unavailable", "probability": None, "level": "UNAVAILABLE",
                "reason": str(error)}
    features = build_features(raw, artefact["medians"])
    probability = estimator.predict_proba_one(features)
    level = "VERY_HIGH"
    for limit, label in level_thresholds:
        if probability < float(limit):
            level = label
            break
    return {
        **base,
        "status": "available",
        "model_name": artefact["model_name"],
        "estimator": artefact["metadata"]["selected_estimator"],
        "probability": round(probability, 4),
        "level": level,
        "note": ("Screening signal from a model trained on synthetic data "
                 "(rain2risk-synthetic-v1); not a field flood probability."),
    }
