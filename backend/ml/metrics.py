"""Classification metrics, hand-written so evaluation needs no dependencies."""

import math


def _clip(p: float) -> float:
    return min(max(p, 1e-12), 1.0 - 1e-12)


def roc_auc(labels: list[int], scores: list[float]) -> float:
    """Rank-based AUC with tie handling (Mann-Whitney U)."""
    positives = sum(labels)
    negatives = len(labels) - positives
    if positives == 0 or negatives == 0:
        raise ValueError("AUC needs both classes present")
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    ranks = [0.0] * len(scores)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        average_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = average_rank
        i = j + 1
    rank_sum_pos = sum(rank for rank, label in zip(ranks, labels) if label == 1)
    return (rank_sum_pos - positives * (positives + 1) / 2.0) / (positives * negatives)


def log_loss(labels: list[int], probabilities: list[float]) -> float:
    return -sum(
        label * math.log(_clip(p)) + (1 - label) * math.log(1.0 - _clip(p))
        for label, p in zip(labels, probabilities)
    ) / len(labels)


def brier_score(labels: list[int], probabilities: list[float]) -> float:
    return sum((p - label) ** 2 for label, p in zip(labels, probabilities)) / len(labels)


def accuracy_at(labels: list[int], probabilities: list[float], threshold: float = 0.5) -> float:
    correct = sum(1 for label, p in zip(labels, probabilities) if (p >= threshold) == (label == 1))
    return correct / len(labels)


def expected_calibration_error(labels: list[int], probabilities: list[float], bins: int = 10) -> float:
    """ECE over equal-width probability bins."""
    total = len(labels)
    error = 0.0
    for b in range(bins):
        low, high = b / bins, (b + 1) / bins
        members = [(label, p) for label, p in zip(labels, probabilities)
                   if low <= p < high or (b == bins - 1 and p == 1.0)]
        if not members:
            continue
        mean_p = sum(p for _, p in members) / len(members)
        mean_y = sum(label for label, _ in members) / len(members)
        error += len(members) / total * abs(mean_p - mean_y)
    return error


def evaluate(labels: list[int], probabilities: list[float]) -> dict[str, float]:
    return {
        "roc_auc": roc_auc(labels, probabilities),
        "log_loss": log_loss(labels, probabilities),
        "brier": brier_score(labels, probabilities),
        "accuracy_at_0.5": accuracy_at(labels, probabilities),
        "ece": expected_calibration_error(labels, probabilities),
    }
