"""Run the predeclared cold-pool round without reading target labels until scoring."""

import argparse
import json
from pathlib import Path
import sys
from time import monotonic, process_time
from unittest.mock import patch

from eval_suite import ROOT, VAL_VIEWS, load_official, load_view, write_json

sys.path.insert(0, str(ROOT))
import predict

import numpy as np

from run_m2_view import evidence
from shop_bootstrap import ShopBootstrap
from src.o1.experiment import CANDIDATES, FOLLOWUP_CANDIDATES, Experiment, Fold
from src.o1.io_utils import read_items
from src.o1.snapshots import SideTables

NAMES = {name: CANDIDATES[name] for name in ("f5", "lgb-xgb")}
NAMES.update(FOLLOWUP_CANDIDATES)


def model_predictions(source, names):
    train = read_items(source / "train.csv", labeled=True)
    test = read_items(source / "test.csv")
    side = SideTables(source)
    phases = []
    fit = Fold.head
    prepare = Fold.__init__

    def timed_prepare(self, learn, score, *args, **kwargs):
        start, cpu = monotonic(), process_time()
        prepare(self, learn, score, *args, **kwargs)
        self.view_batch = int(score["batch_index"].max())
        phases.append({"phase": "feature_design", "batch": self.view_batch,
                       "wall_seconds": monotonic() - start, "cpu_seconds": process_time() - cpu})

    def timed_head(self, key, *args, **kwargs):
        start, cpu = monotonic(), process_time()
        value = fit(self, key, *args, **kwargs)
        elapsed = monotonic() - start
        if elapsed >= 0.005:
            phases.append({"phase": key, "batch": self.view_batch, "rounds": kwargs.get("rounds"),
                           "wall_seconds": elapsed, "cpu_seconds": process_time() - cpu})
        return value

    results = {}
    start, cpu = monotonic(), process_time()
    with patch.object(Fold, "__init__", timed_prepare), patch.object(Fold, "head", timed_head):
        experiment = Experiment(train, test, side, [NAMES[name] for name in names])
        for name in names:
            now = monotonic()
            candidate = NAMES[name]
            outcome = experiment.predict(candidate)
            heads = {"expected": outcome["expected"]}
            if "light_expected" in outcome:
                heads["light_expert"] = outcome["light_expected"]
            results[name] = (outcome, heads, monotonic() - now)
    profile = {"wall_seconds": monotonic() - start, "cpu_seconds": process_time() - cpu, "phases": phases}
    return test, results, profile


def cold_statistics(evaluator, truth, cold, submission, heads):
    keys = submission.index
    measures = {}
    for name, values in {**heads, "blend": submission["score"].to_numpy()}.items():
        scores = dict(zip(keys, np.round(values, 8)))
        measures[name] = evaluator.eval_cold(truth, scores, cold)[3]
    return measures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("view", choices=(*VAL_VIEWS, "Public"))
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--only", nargs="+", choices=tuple(NAMES))
    args = parser.parse_args()
    views = ROOT / "data/experiments/m1"
    official = ROOT / "data/raw/official"
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    test, results, profile = model_predictions(views / args.view, args.only or tuple(NAMES))
    write_json(out / "timing.json", profile)
    if args.view == "Public":
        print(json.dumps(profile, sort_keys=True))
        return
    evaluator = load_official(official, "evaluate")
    truth, items, groups, cold, floor = load_view(evaluator, views, args.view)
    boot = ShopBootstrap(evaluator, truth, items, groups, cold, floor)
    manifest = {"view": args.view, "experiments": {}}
    for name, (result, heads, elapsed) in results.items():
        pred = result["submission"].reindex(test.index)
        metrics = evidence(name, pred, result["diagnostics"], args.view,
                           (official, views, out, evaluator), boot, elapsed)
        metrics["cold_heads"] = cold_statistics(evaluator, truth, cold, result["submission"], heads)
        metrics["official_cold_items"] = sum(cold.values())
        manifest["experiments"][name] = metrics
        print(f"{args.view}/{name} total={metrics['total']:.8f} cold={metrics['cold_ndcg_adj']:.8f}")
    write_json(out / "result.json", manifest)


if __name__ == "__main__":
    main()
