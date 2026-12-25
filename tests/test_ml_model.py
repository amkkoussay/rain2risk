"""Offline tests for the trained-model path (backend/ml).

Covers: dataset determinism and labelling, feature shape/missingness,
estimator sanity, artefact checksum enforcement, training
reproducibility, evaluation reproduction, and API producer labelling
(model numbers labelled ml_model, heuristic numbers labelled heuristic,
missing inputs reported instead of hidden).
"""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from ml import dataset as dataset_module
from ml.estimators import HistogramGradientBoosting, LogisticRegression
from ml.features import FEATURE_NAMES, build_features, missing_inputs, raw_inputs_from_cell
from ml.inference import ArtefactError, load_artefact, predict
from ml.metrics import evaluate, roc_auc
from ml.train import train, write_artefact

THRESHOLDS = [[0.25, "LOW"], [0.5, "MODERATE"], [0.75, "HIGH"], [1.01, "VERY_HIGH"]]
MEDIANS = {"rain_6h_mm": 8.0, "slope_deg": 3.0, "rel_elevation": 0.5,
           "elevation_m": 100.0, "built_up": 0.3, "water_distance_m": 700.0}


class DatasetTests(unittest.TestCase):
    def test_generation_is_deterministic_and_labelled_synthetic(self):
        first = dataset_module.generate(n=200, seed=42)
        second = dataset_module.generate(n=200, seed=42)
        self.assertEqual(first, second)
        self.assertEqual(dataset_module.DATASET_NAME, "rain2risk-synthetic-v1")

    def test_labels_have_both_classes_and_missingness_is_applied(self):
        rows = dataset_module.generate(n=1000, seed=1)
        self.assertEqual({row["label"] for row in rows}, {0, 1})
        self.assertTrue(any(row["raw"]["built_up"] is None for row in rows))

    def test_split_is_stratified_and_disjoint(self):
        rows = dataset_module.generate(n=1000, seed=2)
        train_rows, val_rows, test_rows = dataset_module.stratified_split(rows, seed=2)
        self.assertEqual(len(train_rows) + len(val_rows) + len(test_rows), 1000)
        for split in (train_rows, val_rows, test_rows):
            prevalence = sum(r["label"] for r in split) / len(split)
            self.assertGreater(prevalence, 0.1)
            self.assertLess(prevalence, 0.6)


class FeatureTests(unittest.TestCase):
    def test_feature_vector_shape_and_missing_indicators(self):
        raw = {"rain_6h_mm": 40.0, "slope_deg": None, "rel_elevation": 0.2,
               "elevation_m": 30.0, "built_up": None, "water_distance_m": 100.0}
        features = build_features(raw, MEDIANS)
        self.assertEqual(len(features), len(FEATURE_NAMES))
        self.assertEqual(features[FEATURE_NAMES.index("slope_missing")], 1.0)
        self.assertEqual(features[FEATURE_NAMES.index("built_up_missing")], 1.0)
        self.assertEqual(features[FEATURE_NAMES.index("rain_missing")], 0.0)
        self.assertEqual(missing_inputs(raw), ["slope_deg", "built_up"])

    def test_raw_inputs_from_cell_derives_relative_elevation(self):
        weather = {"rainfall": {"next_6h_mm": 25.0}}
        geo = {"elevation_m": 60.0, "min_elevation_m": 10.0, "max_elevation_m": 110.0,
               "slope_deg": 2.0, "built_up": 0.5, "water_distance_m": 300.0}
        raw = raw_inputs_from_cell(weather, geo)
        self.assertAlmostEqual(raw["rel_elevation"], 0.5)
        self.assertEqual(raw["rain_6h_mm"], 25.0)


class EstimatorTests(unittest.TestCase):
    def test_both_estimators_learn_a_separable_signal(self):
        rows = dataset_module.generate(n=1500, seed=3, apply_missingness=False)
        X = [build_features(row["raw"], MEDIANS) for row in rows]
        y = [row["label"] for row in rows]
        for model in (LogisticRegression(epochs=30),
                      HistogramGradientBoosting(n_trees=60)):
            model.fit(X, y)
            probabilities = [model.predict_proba_one(x) for x in X]
            self.assertTrue(all(0.0 <= p <= 1.0 for p in probabilities))
            self.assertGreater(roc_auc(y, probabilities), 0.75)

    def test_metrics_are_sane_on_perfect_predictions(self):
        metrics = evaluate([0, 1, 0, 1], [0.01, 0.99, 0.02, 0.98])
        self.assertAlmostEqual(metrics["roc_auc"], 1.0)
        self.assertLess(metrics["log_loss"], 0.05)
        self.assertEqual(metrics["accuracy_at_0.5"], 1.0)


class ArtefactTests(unittest.TestCase):
    def test_shipped_artefact_checksum_verifies(self):
        artefact = load_artefact()
        self.assertEqual(artefact["metadata"]["dataset_kind"], "synthetic")
        self.assertEqual(artefact["feature_names"], list(FEATURE_NAMES))

    def test_tampered_artefact_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            artefact_path = Path(tmp) / "artefact.json"
            checksum_path = Path(tmp) / "artefact.sha256"
            artefact_path.write_text(json.dumps({"model_name": "x"}), encoding="utf-8")
            checksum_path.write_text("0" * 64 + "  artefact.json\n", encoding="utf-8")
            with self.assertRaises(ArtefactError):
                load_artefact(artefact_path, checksum_path)

    def test_training_is_reproducible(self):
        first = train(n=2000, seed=99, gbdt_trees=40)
        second = train(n=2000, seed=99, gbdt_trees=40)
        with tempfile.TemporaryDirectory() as tmp:
            digests = []
            for index, artefact in enumerate((first, second)):
                digest = write_artefact(
                    artefact,
                    Path(tmp) / f"a{index}.json",
                    Path(tmp) / f"a{index}.sha256",
                )
                digests.append(digest)
            self.assertEqual(digests[0], digests[1])
            payload = (Path(tmp) / "a0.json").read_bytes()
            self.assertEqual(hashlib.sha256(payload).hexdigest(), digests[0])


class InferenceTests(unittest.TestCase):
    def test_prediction_is_labelled_and_bounded(self):
        weather = {"rainfall": {"next_6h_mm": 80.0}}
        geo = {"elevation_m": 5.0, "min_elevation_m": 0.0, "max_elevation_m": 100.0,
               "slope_deg": 0.5, "built_up": 0.9, "water_distance_m": 50.0}
        result = predict(weather, geo, THRESHOLDS)
        self.assertEqual(result["produced_by"], "ml_model")
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["dataset_kind"], "synthetic")
        self.assertTrue(0.0 <= result["probability"] <= 1.0)
        self.assertEqual(result["inputs_missing"], [])

    def test_missing_inputs_are_reported_not_hidden(self):
        weather = {"rainfall": {"next_6h_mm": 10.0}}
        geo = {"elevation_m": None, "min_elevation_m": None, "max_elevation_m": None,
               "slope_deg": None, "built_up": None, "water_distance_m": None}
        result = predict(weather, geo, THRESHOLDS)
        self.assertEqual(set(result["inputs_missing"]),
                         {"slope_deg", "rel_elevation", "built_up", "water_distance_m"})

    def test_all_inputs_missing_is_unavailable(self):
        result = predict({"rainfall": {}}, {}, THRESHOLDS)
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["probability"])
        self.assertEqual(result["level"], "UNAVAILABLE")

    def test_heavier_rain_on_flat_built_up_land_scores_higher(self):
        geo = {"elevation_m": 5.0, "min_elevation_m": 0.0, "max_elevation_m": 100.0,
               "slope_deg": 0.5, "built_up": 0.9, "water_distance_m": 50.0}
        dry = predict({"rainfall": {"next_6h_mm": 0.0}}, geo, THRESHOLDS)
        wet = predict({"rainfall": {"next_6h_mm": 90.0}}, geo, THRESHOLDS)
        self.assertGreater(wet["probability"], dry["probability"])


class ApiLabellingTests(unittest.TestCase):
    def test_analyze_labels_each_producer(self):
        from api import analyze as analyze_module

        cell = {"cell_id": "c1", "lat": 36.8, "lon": 10.18,
                "bounds": [[36.79, 10.17], [36.81, 10.19]],
                "elevation_m": 10.0, "slope_deg": 1.0,
                "built_up_fraction": None, "water_fraction": 0.0,
                "water_distance_m": 200.0, "building_count": 3,
                "land_cover_class": None, "raw_class_codes": []}
        weather = {"rainfall": {"next_6h_mm": 45.0, "status": "available",
                                "coverage_hours": {"6h": 6}}, "status": "available"}
        with patch.object(analyze_module, "get_global_grid",
                          return_value=([cell], {}, {})), \
             patch.object(analyze_module, "get_weather", return_value=weather):
            payload = analyze_module.analyze(36.8, 10.18)

        self.assertEqual(payload["risk"]["produced_by"], "heuristic")
        self.assertEqual(payload["model_risk"]["produced_by"], "ml_model")
        self.assertEqual(payload["model_risk"]["status"], "available")
        self.assertIn("built_up", payload["model_risk"]["inputs_missing"])
        properties = payload["grid"]["features"][0]["properties"]
        self.assertEqual(properties["risk_produced_by"], "heuristic")
        self.assertEqual(properties["model_produced_by"], "ml_model")
        self.assertIsNotNone(properties["model_probability"])

    def test_all_unavailable_does_not_crash_and_stays_unavailable(self):
        # Regression: round(None) crashed /api/analyze when every factor
        # was unavailable; unavailable must stay unavailable, not 400.
        from api import analyze as analyze_module

        cell = {"cell_id": "c1", "lat": 36.8, "lon": 10.18,
                "bounds": [[36.79, 10.17], [36.81, 10.19]],
                "elevation_m": None, "slope_deg": None,
                "built_up_fraction": None, "water_fraction": None,
                "water_distance_m": None, "building_count": None,
                "land_cover_class": None, "raw_class_codes": []}
        weather = {"rainfall": {"next_6h_mm": None, "status": "unavailable",
                                "coverage_hours": {"6h": 0}}, "status": "unavailable"}
        with patch.object(analyze_module, "get_global_grid",
                          return_value=([cell], {}, {})), \
             patch.object(analyze_module, "get_weather", return_value=weather):
            payload = analyze_module.analyze(36.8, 10.18)
        self.assertIsNone(payload["risk"]["score"])
        self.assertEqual(payload["risk"]["level"], "UNAVAILABLE")
        self.assertEqual(payload["model_risk"]["status"], "unavailable")
        self.assertIsNone(payload["grid"]["features"][0]["properties"]["risk_score"])


if __name__ == "__main__":
    unittest.main()
