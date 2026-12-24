"""Offline tests for params.json loading, validation, and cache bounds."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from project_config import PARAMS, load_params
from risk.thresholds import RAINFALL_POINTS, WEIGHTS


class ParamsTests(unittest.TestCase):
    def test_weights_sum_to_one(self) -> None:
        self.assertAlmostEqual(sum(WEIGHTS.values()), 1.0)
        self.assertAlmostEqual(sum(PARAMS["heuristic_weights"].values()), 1.0)

    def test_rainfall_points_sorted(self) -> None:
        self.assertEqual([p[0] for p in RAINFALL_POINTS],
                         sorted(p[0] for p in RAINFALL_POINTS))

    def test_bad_weights_rejected(self) -> None:
        bad = json.loads(json.dumps(PARAMS))
        bad["heuristic_weights"]["rainfall"] = 0.9
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "params.json"
            path.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_params(path)

    def test_timeouts_and_cache_positive(self) -> None:
        self.assertTrue(all(v > 0 for v in PARAMS["timeouts_seconds"].values()))
        self.assertTrue(all(v > 0 for v in PARAMS["cache"].values()))

    def test_backend_api_package_is_explicit(self) -> None:
        # backend/api must be a real package, distinct from repo-root api/
        # (Vercel entrypoints), so `from api.weather import ...` in tests
        # resolves unambiguously once backend/ is on sys.path.
        import api.weather

        self.assertIn("backend", Path(api.weather.__file__).parts)


if __name__ == "__main__":
    unittest.main()
