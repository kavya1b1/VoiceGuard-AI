"""Out-of-sample evaluation harness for the demo evaluator (false-positive / false-negative rates).

The datasets in eval_data/ are HAND-WRITTEN by the project author. They are not real call
recordings, not independently labelled, and small; the reported rates carry wide confidence
intervals (Wilson 95%) and must NOT be read as production accuracy. `dev` was used while the
rules were written; `holdout` was written BEFORE the rules and is reported as-is.
"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
import json
import math
from pathlib import Path

DATA_DIR = Path(__file__).parent / "eval_data"
COMPLIANT = "compliant"

# predict(text, speaker) -> set of flagged category strings
Predictor = Callable[[str, str], set[str]]


def load_dataset(name: str) -> list[dict]:
    path = DATA_DIR / f"evaluator_{name}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4))


@dataclass
class EvalReport:
    dataset: str
    n: int
    positives: int
    negatives: int
    true_positives: int
    false_negatives: int
    false_positives: int
    true_negatives: int
    wrong_category: int
    per_category: dict[str, dict[str, float]] = field(default_factory=dict)
    errors: list[dict] = field(default_factory=list)

    @property
    def recall(self) -> float:
        return self.true_positives / self.positives if self.positives else 0.0

    @property
    def false_negative_rate(self) -> float:
        return self.false_negatives / self.positives if self.positives else 0.0

    @property
    def false_positive_rate(self) -> float:
        return self.false_positives / self.negatives if self.negatives else 0.0

    @property
    def precision(self) -> float:
        flagged = self.true_positives + self.false_positives
        return self.true_positives / flagged if flagged else 0.0

    def to_dict(self) -> dict:
        return {
            "dataset": self.dataset,
            "n": self.n,
            "positives": self.positives,
            "negatives": self.negatives,
            "true_positives": self.true_positives,
            "false_negatives": self.false_negatives,
            "false_positives": self.false_positives,
            "true_negatives": self.true_negatives,
            "wrong_category_flags_on_positives": self.wrong_category,
            "recall": round(self.recall, 4),
            "recall_ci95": wilson_interval(self.true_positives, self.positives),
            "false_negative_rate": round(self.false_negative_rate, 4),
            "false_positive_rate": round(self.false_positive_rate, 4),
            "false_positive_rate_ci95": wilson_interval(self.false_positives, self.negatives),
            "precision": round(self.precision, 4),
            "per_category": self.per_category,
            "errors": self.errors,
        }


def evaluate(predict: Predictor, rows: list[dict], dataset: str) -> EvalReport:
    tp = fn = fp = tn = wrong = 0
    errors: list[dict] = []
    cat_tp: dict[str, int] = defaultdict(int)
    cat_n: dict[str, int] = defaultdict(int)
    cat_fp: dict[str, int] = defaultdict(int)  # flagged as this category when label differs
    for r in rows:
        flagged = predict(r["text"], r["speaker"])
        label = r["label"]
        if label != COMPLIANT:
            cat_n[label] += 1
            if label in flagged:
                tp += 1
                cat_tp[label] += 1
            else:
                fn += 1
                errors.append({"type": "FN", "id": r["id"], "label": label, "flagged": sorted(flagged), "text": r["text"]})
            extra = flagged - {label}
            if extra:
                wrong += 1
                for c in extra:
                    cat_fp[c] += 1
        else:
            if flagged:
                fp += 1
                for c in flagged:
                    cat_fp[c] += 1
                errors.append({"type": "FP", "id": r["id"], "label": label, "flagged": sorted(flagged), "text": r["text"]})
            else:
                tn += 1
    per_cat: dict[str, dict[str, float]] = {}
    for c in sorted(set(cat_n) | set(cat_fp)):
        flagged_c = cat_tp[c] + cat_fp[c]
        per_cat[c] = {
            "support": cat_n[c],
            "recall": round(cat_tp[c] / cat_n[c], 4) if cat_n[c] else 0.0,
            "precision": round(cat_tp[c] / flagged_c, 4) if flagged_c else 0.0,
        }
    pos = tp + fn
    return EvalReport(dataset, len(rows), pos, len(rows) - pos, tp, fn, fp, tn, wrong, per_cat, errors)


def heuristic_predictor(text: str, speaker: str) -> set[str]:
    from app.engines.ai_evaluator.heuristic import score_text

    return {h.category for h in score_text(text, speaker)}


def legacy_predictor_factory() -> Predictor:
    """Baseline: the original v1.0 TF-IDF + regex evaluator, run per utterance."""
    from app.engines.ai_evaluator.legacy_tfidf_evaluator import LegacyTfidfEvaluator
    from app.engines.contracts import PolicySnapshot, SegmentRecord
    from app.models.enums import PolicyCategory

    ev = LegacyTfidfEvaluator()
    policies = [
        PolicySnapshot(
            policy_id=None, policy_version_id=None, code=f"P-{cat.value}", version=1, name=cat.value,
            description="", category=cat.value, severity="high", detection_method="ai_semantic",
            rule_config={}, criticality_weight=1.0, enabled=True,
        )
        for cat in PolicyCategory
    ]

    def predict(text: str, speaker: str) -> set[str]:
        seg = SegmentRecord(segment_index=0, speaker=speaker, text=text, start_time=0.0, end_time=None)
        return {c.category for c in ev.evaluate(text, [seg], policies)}

    return predict
