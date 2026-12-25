"""Reproduce the held-out evaluation from the shipped artefact.

Regenerates rain2risk-synthetic-v1 with the artefact's seed, re-derives
the same stratified test split, scores it with the shipped model and with
the heuristic baseline, and checks the numbers match the artefact
metadata. Exits non-zero if they drift.

Usage: python scripts/evaluate_model.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from ml import dataset as dataset_module
from ml.estimators import estimator_from_dict
from ml.features import build_features
from ml.inference import load_artefact
from ml.metrics import evaluate
from ml.train import heuristic_probabilities

TOLERANCE = 1e-9


def main() -> int:
    artefact = load_artefact()
    metadata = artefact["metadata"]
    rows = dataset_module.generate(n=metadata["n_total"], seed=metadata["seed"])
    _, _, test_rows = dataset_module.stratified_split(rows, seed=metadata["seed"])
    labels = [row["label"] for row in test_rows]

    estimator = estimator_from_dict(artefact["estimator"])
    model_probabilities = [
        estimator.predict_proba_one(build_features(row["raw"], artefact["medians"]))
        for row in test_rows
    ]
    reproduced = {
        "model": evaluate(labels, model_probabilities),
        "heuristic_baseline": evaluate(labels, heuristic_probabilities(test_rows)),
    }

    print(f"Held-out test split of {metadata['dataset']} (synthetic), "
          f"n={len(test_rows)}, prevalence={sum(labels) / len(labels):.3f}")
    print(f"{'producer':<22}{'AUC':>8}{'log-loss':>10}{'Brier':>8}{'acc@.5':>8}{'ECE':>8}")
    for name, metrics in reproduced.items():
        print(f"{name:<22}{metrics['roc_auc']:>8.4f}{metrics['log_loss']:>10.4f}"
              f"{metrics['brier']:>8.4f}{metrics['accuracy_at_0.5']:>8.4f}{metrics['ece']:>8.4f}")
    print("Synthetic-data metrics only; not field flood accuracy.")

    drift = []
    for producer, metrics in reproduced.items():
        for metric, value in metrics.items():
            recorded = metadata["test_metrics"][producer][metric]
            if abs(value - recorded) > TOLERANCE:
                drift.append(f"{producer}.{metric}: reproduced {value} != recorded {recorded}")
    if drift:
        print("MISMATCH with artefact metadata:", *drift, sep="\n  ")
        return 1
    print("Reproduced metrics match artefact metadata.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
