"""Measure demo-evaluator false positives / false negatives on hand-written dev + holdout sets.

Usage: python scripts/evaluate_evaluator.py [--out docs/evaluator_eval_results.json]
Compares the CURRENT heuristic evaluator with the frozen ORIGINAL v1.0 TF-IDF evaluator.
The datasets are small, hand-written and not production data - see evaluation.py.
"""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.engines.ai_evaluator import evaluation as ev  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="docs/evaluator_eval_results.json")
    args = parser.parse_args()

    legacy = ev.legacy_predictor_factory()
    results = {
        "disclaimer": (
            "Hand-written, author-labelled sets (dev n=39, holdout n=80, stress n=30; stress = deliberately hard, never tuned against). Not real call data; "
            "not production accuracy. Wide confidence intervals."
        ),
        "current_heuristic": {},
        "legacy_v1_tfidf_baseline": {},
    }
    for name in ("dev", "holdout", "stress"):
        rows = ev.load_dataset(name)
        results["current_heuristic"][name] = ev.evaluate(ev.heuristic_predictor, rows, name).to_dict()
        results["legacy_v1_tfidf_baseline"][name] = ev.evaluate(legacy, rows, name).to_dict()

    Path(args.out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    for label, block in (("CURRENT", results["current_heuristic"]), ("LEGACY v1", results["legacy_v1_tfidf_baseline"])):
        for name, r in block.items():
            print(
                f"{label:9s} {name:8s} n={r['n']:3d} recall={r['recall']:.3f} "
                f"FNR={r['false_negative_rate']:.3f} FPR={r['false_positive_rate']:.3f} "
                f"precision={r['precision']:.3f} (FN={r['false_negatives']}, FP={r['false_positives']}, wrongcat={r['wrong_category_flags_on_positives']})"
            )


if __name__ == "__main__":
    main()
