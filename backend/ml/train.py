"""Training pipeline: generate -> split -> fit both -> select -> artefact.

Selection rule, fixed before seeing test numbers: the candidate with the
lower validation log-loss ships; the test split is touched once, for the
reported metrics. The heuristic is scored on the same test rows as the
baseline (its 0-100 score divided by 100 -- it is not a probability, which
is exactly why its log-loss/Brier are shown next to AUC).

The artefact is deterministic for a given seed: no timestamps, sorted
keys, so retraining reproduces the identical file and checksum.
"""

import hashlib
import json
import statistics
from pathlib import Path
from typing import Any

from . import dataset as dataset_module
from .estimators import HistogramGradientBoosting, LogisticRegression
from .features import FEATURE_NAMES, RAW_INPUTS, build_features
from .metrics import evaluate

ARTEFACT_PATH = Path(__file__).resolve().parent / "artefact.json"
CHECKSUM_PATH = Path(__file__).resolve().parent / "artefact.sha256"
MODEL_NAME = "rain2risk-gbdt-synthetic-v1"


def _medians(rows: list[dict[str, Any]]) -> dict[str, float]:
    medians = {}
    for name in (*RAW_INPUTS, "elevation_m"):
        present = [row["raw"][name] for row in rows if row["raw"].get(name) is not None]
        medians[name] = statistics.median(present)
    return medians


def _xy(rows, medians):
    X = [build_features(row["raw"], medians) for row in rows]
    y = [row["label"] for row in rows]
    return X, y


def heuristic_probabilities(rows: list[dict[str, Any]]) -> list[float]:
    """Score rows with the existing heuristic, as the baseline producer.

    Imported lazily: risk.scoring reads params.json via project_config,
    which needs backend/ on sys.path (true for the app, scripts and tests).
    """
    from risk.scoring import calculate_risk

    probabilities = []
    for row in rows:
        raw = row["raw"]
        weather = {"rainfall": {"next_6h_mm": raw.get("rain_6h_mm"),
                                "coverage_hours": {"6h": 6 if raw.get("rain_6h_mm") is not None else 0}}}
        # Reconstruct a grid context consistent with rel_elevation so the
        # heuristic's relative-elevation factor sees the same information.
        rel = raw.get("rel_elevation")
        elevation = raw.get("elevation_m")
        if rel is not None and elevation is not None:
            span = 100.0
            low = elevation - rel * span
            high = low + span
        else:
            low = high = None
        geo = {
            "slope_deg": raw.get("slope_deg"),
            "elevation_m": elevation,
            "min_elevation_m": low,
            "max_elevation_m": high,
            "built_up": raw.get("built_up"),
            "water_distance_m": raw.get("water_distance_m"),
        }
        result = calculate_risk(weather, geo)
        probabilities.append((result.score or 0.0) / 100.0)
    return probabilities


def train(n: int = dataset_module.DEFAULT_N, seed: int = dataset_module.DEFAULT_SEED,
          gbdt_trees: int = 300) -> dict[str, Any]:
    """Train both candidates and return the artefact dict (not yet written)."""
    rows = dataset_module.generate(n=n, seed=seed)
    train_rows, val_rows, test_rows = dataset_module.stratified_split(rows, seed=seed)
    medians = _medians(train_rows)

    X_train, y_train = _xy(train_rows, medians)
    X_val, y_val = _xy(val_rows, medians)
    X_test, y_test = _xy(test_rows, medians)

    candidates = {
        "logistic_regression": LogisticRegression(seed=seed),
        # Depth 2 chosen on validation log-loss over depth 3/4 variants;
        # it still loses to logistic regression on this data (see model
        # card) -- the signal is largely additive in the engineered
        # features and the unobserved-wetness noise dominates.
        "histogram_gradient_boosting": HistogramGradientBoosting(
            n_trees=gbdt_trees, max_depth=2),
    }
    validation: dict[str, dict[str, float]] = {}
    for name, model in candidates.items():
        model.fit(X_train, y_train)
        probabilities = [model.predict_proba_one(x) for x in X_val]
        validation[name] = evaluate(y_val, probabilities)

    selected_name = min(validation, key=lambda name: validation[name]["log_loss"])
    selected = candidates[selected_name]

    test_probabilities = [selected.predict_proba_one(x) for x in X_test]
    heuristic = heuristic_probabilities(test_rows)

    # Permutation importance on validation: AUC drop when one feature
    # column is shuffled (deterministic seed). Reported in the model card
    # so the shipped model's drivers are inspectable, not asserted.
    import random as _random

    from .metrics import roc_auc

    base_auc = roc_auc(y_val, [selected.predict_proba_one(x) for x in X_val])
    rng = _random.Random(seed + 2)
    importance = {}
    for j, name in enumerate(FEATURE_NAMES):
        shuffled = [row[:] for row in X_val]
        column = [row[j] for row in shuffled]
        rng.shuffle(column)
        for row, value in zip(shuffled, column):
            row[j] = value
        shuffled_auc = roc_auc(y_val, [selected.predict_proba_one(x) for x in shuffled])
        importance[name] = base_auc - shuffled_auc

    # Complete-input slice: same test rows regenerated without masking is
    # not possible post-hoc, so report the subset that arrived complete.
    complete_idx = [i for i, row in enumerate(test_rows)
                    if all(row["raw"].get(name) is not None for name in RAW_INPUTS)]

    artefact = {
        "model_name": MODEL_NAME,
        "estimator": selected.to_dict(),
        "feature_names": list(FEATURE_NAMES),
        "medians": medians,
        "metadata": {
            "dataset": dataset_module.DATASET_NAME,
            "dataset_kind": "synthetic",
            "seed": seed,
            "n_total": n,
            "n_train": len(train_rows),
            "n_validation": len(val_rows),
            "n_test": len(test_rows),
            "test_prevalence": sum(y_test) / len(y_test),
            "selected_by": "lowest validation log-loss",
            "selected_estimator": selected_name,
            "permutation_importance_validation_auc_drop": importance,
            "validation_metrics": validation,
            "test_metrics": {
                "model": evaluate(y_test, test_probabilities),
                "heuristic_baseline": evaluate(y_test, heuristic),
                "model_complete_inputs_only": evaluate(
                    [y_test[i] for i in complete_idx],
                    [test_probabilities[i] for i in complete_idx],
                ),
                "n_complete_inputs": len(complete_idx),
            },
            "honesty": (
                "Trained and evaluated on synthetic data only "
                "(rain2risk-synthetic-v1). Metrics describe fit to the "
                "documented generative process, not field flood accuracy."
            ),
        },
    }
    return artefact


def write_artefact(artefact: dict[str, Any], artefact_path: Path = ARTEFACT_PATH,
                   checksum_path: Path = CHECKSUM_PATH) -> str:
    payload = json.dumps(artefact, sort_keys=True, separators=(",", ":")).encode("utf-8")
    artefact_path.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    checksum_path.write_text(f"{digest}  artefact.json\n", encoding="utf-8")
    return digest
