"""Compare Bayes decisions with global and per-category rank thresholds in temporal folds."""

import argparse
from pathlib import Path
import sys

from eval_suite import ROOT, load_official, load_view, write_json

sys.path.insert(0, str(ROOT))
import predict

import numpy as np
import pandas as pd

from run_m2_view import evidence
from shop_bootstrap import interval, ShopBootstrap
from src.o1.config import COST_ALLOW, COST_REJECT, TIERS
from src.o1.experiment import CANDIDATES, Experiment
from src.o1.io_utils import read_items
from src.o1.ranking import bucket_keys, merge_ranking
from src.o1.snapshots import SideTables


def threshold(scores, labels):
    order = np.argsort(-scores, kind="stable")
    s, y = scores[order], labels[order]
    delta = np.asarray(COST_ALLOW)[y] - np.asarray(COST_REJECT)[y]
    savings = np.r_[0, np.cumsum(delta)]
    cut = np.r_[np.nextafter(s[0], np.inf), s]
    distinct = np.r_[True, s != np.r_[s[1:], np.nan]]
    index = np.flatnonzero(distinct)[np.argmin(savings[distinct])]
    return float(cut[index])


def fit(source, output):
    train = read_items(source / "train.csv", labeled=True)
    test = read_items(source / "test.csv").iloc[:1]
    candidate = CANDIDATES["calibrated"]
    experiment = Experiment(train, test, SideTables(source), [candidate])
    _, _, diag, weights, routing = experiment.time_calibration(candidate)
    if not routing:
        result = {"fallback_defaults": True, "global": 0.5, "per_category": {}, "folds": []}
    else:
        s = np.concatenate([merge_ranking(heads, routes, weights) for heads, routes, _ in routing])
        targets = pd.concat([items for _, _, items in routing])
        y = pd.Categorical(targets["tier"], categories=TIERS).codes
        group = bucket_keys(targets).to_numpy()
        per = {}
        for name in sorted(set(group)):
            selected = group == name
            if selected.sum() >= 20:
                per[name] = threshold(s[selected], y[selected])
        result = {"fallback_defaults": False, "global": threshold(s, y), "per_category": per,
                  "folds": diag["folds"]}
    write_json(output, result)
    print(f"Threshold fit completed using folds={result['folds']}")


def evaluate(experiment_root, views, official, thresholds, output):
    import json

    evaluator = load_official(official, "evaluate")
    parameters = json.loads(thresholds.read_text(encoding="utf-8"))
    result = {}
    for view in ("Val-Std", "Val-Lag2"):
        raw = experiment_root / view
        nominal = json.loads((raw / "result.json").read_text(encoding="utf-8"))["experiments"]["calibrated"]
        base = pd.read_csv(raw / "calibrated.csv", index_col="item_id")
        truth, items, groups, cold, floor = load_view(evaluator, views, view)
        boot = ShopBootstrap(evaluator, truth, items, groups, cold, floor)
        out = output / view
        out.mkdir(parents=True, exist_ok=False)
        result[view] = {}
        for key in ("global", "per_category"):
            limits = np.full(len(base), parameters["global"])
            if key == "per_category":
                limits = [parameters[key].get(groups[item], parameters["global"]) for item in base.index]
            alternative = base.assign(decision=np.where(base["score"] >= limits, "放行", "驳回"))
            metrics = evidence(f"h1-{key}", alternative, {"folds": parameters["folds"]}, view,
                               (official, views, out, evaluator), boot, 0)
            delta = (np.array(nominal["bootstrap_draws"]["decision_increment"])
                     - np.array(metrics["bootstrap_draws"]["decision_increment"]))
            result[view][key] = {
                **metrics, "bayes_increment": nominal["decision_increment"],
                "bayes_minus_rank_ci95": interval(delta),
            }
            print(f"{view}/{key} direct={metrics['decision_increment']:.8f} "
                  f"bayes={nominal['decision_increment']:.8f} paired_ci95={interval(delta)}")
    write_json(output / "result.json", result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("fit", "evaluate"))
    parser.add_argument("--root", type=Path, default=ROOT / "data/experiments/m2")
    args = parser.parse_args()
    root = args.root.resolve()
    views = ROOT / "data/experiments/m1"
    if args.action == "fit":
        fit(views / "Val-Std", root / "h1-thresholds.json")
    else:
        evaluate(root, views, ROOT / "data/raw/official", root / "h1-thresholds.json", root / "h1-tuned")


if __name__ == "__main__":
    main()
