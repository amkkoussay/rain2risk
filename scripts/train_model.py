"""Train the Rain2Risk model and write the checksummed artefact.

Usage: python scripts/train_model.py [--n 12000] [--seed 20261225]

Deterministic: same seed -> identical artefact bytes and checksum.
Data is the named synthetic set rain2risk-synthetic-v1 (see
backend/ml/dataset.py and docs/model-card.md); no field accuracy is
claimed anywhere in the output.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from ml.train import train, write_artefact


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n", type=int, default=12000)
    parser.add_argument("--seed", type=int, default=20261225)
    args = parser.parse_args()

    artefact = train(n=args.n, seed=args.seed)
    digest = write_artefact(artefact)
    metadata = artefact["metadata"]
    print(f"dataset: {metadata['dataset']} (synthetic), seed={metadata['seed']}, "
          f"n={metadata['n_total']} "
          f"(train {metadata['n_train']} / val {metadata['n_validation']} / test {metadata['n_test']})")
    print(f"selected: {metadata['selected_estimator']} ({metadata['selected_by']})")
    print(json.dumps(metadata["test_metrics"], indent=2, sort_keys=True))
    print(f"artefact sha256: {digest}")


if __name__ == "__main__":
    main()
